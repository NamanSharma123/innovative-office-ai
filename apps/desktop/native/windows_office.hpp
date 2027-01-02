// What the editor library needs on Windows in place of the POSIX calls: a deadline, short waits and the check of the walls.
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <atomic>
#include <cstring>
#include <functional>
#include <future>
#include <thread>
#include <utility>

static std::atomic<unsigned long long> deadline{0};
// Ends the process if one request takes too long, as alarm(2) does.
static void alarm(unsigned seconds) {
#ifdef IOAI_DIAGNOSIS
    seconds *= 15;  // a debugger takes its time
#endif
    static std::once_flag once;
    deadline = seconds ? GetTickCount64() + seconds * 1000ULL : 0;
    std::call_once(once, [] {
        std::thread([] {
            for (;;) {
                Sleep(200);
                const auto end = deadline.load();
                if (end && GetTickCount64() > end) TerminateProcess(GetCurrentProcess(), 14);
            }
        }).detach();
    });
}
// The work is written and this process belongs to one document: the engine's own shutdown is not needed.
[[noreturn]] static void leave(int code) {
    fflush(stdout);
    TerminateProcess(GetCurrentProcess(), static_cast<UINT>(code));
    for (;;) Sleep(1000);
}
// LibreOffice owns its windows on a thread of its own, and while that thread waits for the engine's lock it does not
// answer messages (it runs in COM's multithreaded mode). A document opened from any other thread holds that lock and
// waits for just such an answer: both stop for good. So all work is done on the engine's own thread, on a second stack
// (a fiber). Whenever the work waits, the engine's loop goes on with its timers, redraws and commands.
namespace engine_thread {
constexpr UINT BEGIN = WM_APP + 0x1A5, WAKE = WM_APP + 0x1A6;
constexpr UINT_PTR PAUSE = 0x10A1;
static HWND window = nullptr;
static WNDPROC original = nullptr;
static void *loop = nullptr, *work = nullptr;
static std::function<int()> task;

static void CALLBACK run(void*) { leave(task()); }
static void resume() {
    // Messages also arrive while the work itself is inside the engine. Then it is not waiting.
    if (loop && work && GetCurrentFiber() == loop) SwitchToFiber(work);
}
static void wait() { SwitchToFiber(loop); }
static LRESULT CALLBACK message(HWND target, UINT kind, WPARAM first, LPARAM second) {
    if (kind == BEGIN && !loop) {
        loop = ConvertThreadToFiberEx(nullptr, FIBER_FLAG_FLOAT_SWITCH);
        if (loop) work = CreateFiberEx(1 << 16, 1 << 24, FIBER_FLAG_FLOAT_SWITCH, run, nullptr);
        if (!work) leave(17);
        resume();
        return 0;
    }
    if (kind == WAKE || (kind == WM_TIMER && first == PAUSE)) {
        if (kind == WM_TIMER) KillTimer(target, PAUSE);
        resume();
        return 0;
    }
    return CallWindowProcW(original, target, kind, first, second);
}
// Does not return if it succeeds: the process ends with the code of the work.
static int perform(std::function<int()> what) {
    while ((window = FindWindowExW(nullptr, window, L"SALCOMWND", nullptr))) {
        DWORD process = 0;
        GetWindowThreadProcessId(window, &process);
        if (process == GetCurrentProcessId()) break;
    }
    if (!window) return 15;
    task = std::move(what);
    original = reinterpret_cast<WNDPROC>(GetWindowLongPtrW(window, GWLP_WNDPROC));
    if (!original || !SetWindowLongPtrW(window, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(message))
        || !PostMessageW(window, BEGIN, 0, 0)) return 16;
    for (;;) Sleep(INFINITE);
}
}
static void usleep(unsigned microseconds) {
    const auto end = GetTickCount64() + (microseconds + 999) / 1000;
    for (auto now = GetTickCount64(); now < end; now = GetTickCount64()) {
        if (!SetTimer(engine_thread::window, engine_thread::PAUSE, static_cast<UINT>(end - now), nullptr)) leave(18);
        engine_thread::wait();
    }
}
// Asked for a picture, LibreOffice 26.8.3 gives its drawing surface a size with a function that only its Linux drawing
// has: on Windows SalVirtualDevice::SetSizeUsingBuffer does nothing and returns false. Writer and Impress then set the
// size once more themselves. Calc does not, so every worksheet was drawn on a surface of one pixel and came out black.
// This sends the engine's three calls of that function to the one Writer and Impress use. Only this process's memory
// changes, before the engine starts, and only if the function begins exactly as in the pinned engine.
namespace drawing_size {
using Plain = bool (*)(void* device, const void* size, bool erase, bool transparent);
static Plain plain = nullptr;
static bool set(void* device, const void* size, double, const void*, unsigned char*) {
    return plain(device, size, false, false);
}
static bool correct(HMODULE engine) {
    plain = reinterpret_cast<Plain>(GetProcAddress(engine, "?SetOutputSizePixel@VirtualDevice@@QEAA_NAEBVSize@@_N1@Z"));
    auto* at = reinterpret_cast<unsigned char*>(GetProcAddress(
        engine, "?SetOutputSizePixelScaleOffsetAndLOKBuffer@VirtualDevice@@QEAA_NAEBVSize@@NAEBVPoint@@PEAE@Z"));
    const unsigned char known[] = {0x48, 0x89, 0x5c, 0x24, 0x10, 0x48, 0x89, 0x74, 0x24, 0x18, 0x57, 0xb8, 0x40, 0, 0, 0};
    if (!plain || !at || memcmp(at, known, sizeof(known))) return false;
    unsigned char jump[12] = {0x48, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xe0};  // mov rax, set; jmp rax
    const auto target = reinterpret_cast<unsigned long long>(&set);
    memcpy(jump + 2, &target, sizeof(target));
    // Never writable and executable at once, and no new places for indirect calls.
    DWORD before = 0, ignored = 0;
    if (!VirtualProtect(at, sizeof(jump), PAGE_READWRITE, &before)) return false;
    memcpy(at, jump, sizeof(jump));
    if (!VirtualProtect(at, sizeof(jump), before | PAGE_TARGETS_NO_UPDATE, &ignored)) return false;
    return FlushInstructionCache(GetCurrentProcess(), at, sizeof(jump)) != 0;
}
}
// The engine leaves the surroundings of a Writer page unpainted, and its Windows drawing gives those as black, with the
// page's shadow (a see-through middle grey, at most a third of it) already mixed into that black. The page shows its
// own colour there. From each side of a line that begins in pure black, up to the page's edge: black becomes
// transparent, and the shadow is given back as the see-through grey it was.
static void clear_surroundings(std::vector<unsigned char>& pixels, int width) {
    const auto outside = [](const unsigned char* at) {
        return at[0] == at[1] && at[1] == at[2] && at[0] <= 48 && at[3] == 255;
    };
    const auto restore = [](unsigned char* at) {
        at[3] = static_cast<unsigned char>(at[0] * 2);
        at[0] = at[1] = at[2] = at[0] ? 128 : 0;
    };
    for (size_t line = 0; line + size_t(width) * 4 <= pixels.size(); line += size_t(width) * 4) {
        unsigned char *from = pixels.data() + line, *to = from + (size_t(width) - 1) * 4;
        if (!from[0]) for (; from <= to && outside(from); from += 4) restore(from);
        if (to > from && !to[0]) for (; to > from && outside(to); to -= 4) restore(to);
    }
}
#ifdef IOAI_DIAGNOSIS
static void stage(const char* name) { fprintf(stderr, "[%llu] %s\n", GetTickCount64(), name); fflush(stderr); }
#else
static void stage(const char*) {}
#endif
// LibreOffice sends typing and commands to the frame that is active, and on Windows a frame becomes active only when
// its window has the keyboard. The document's window is hidden and never gets it by itself. This gives it the keyboard
// within this process alone: the window in front, and where the user's keys go, do not change.
static BOOL CALLBACK larger_frame(HWND window, LPARAM found) {
    wchar_t name[32] = L"";
    RECT box{};
    GetClassNameW(window, name, 32);
    GetWindowRect(window, &box);
#ifdef IOAI_DIAGNOSIS
    fprintf(stderr, "window %ls visible %d enabled %d owned %d size %ldx%ld\n", name, IsWindowVisible(window),
            IsWindowEnabled(window), GetWindow(window, GW_OWNER) != nullptr, box.right - box.left, box.bottom - box.top);
#endif
    if (wcscmp(name, L"SALFRAME") || !IsWindowEnabled(window)) return TRUE;
    auto& best = *reinterpret_cast<std::pair<HWND, long long>*>(found);
    const long long area = static_cast<long long>(box.right - box.left) * (box.bottom - box.top);
    if (!best.first || area > best.second) best = {window, area};
    return TRUE;
}
static bool focus_document() {
    if (GetFocus()) return true;
    std::pair<HWND, long long> best{nullptr, 0};
    EnumThreadWindows(GetCurrentThreadId(), larger_frame, reinterpret_cast<LPARAM>(&best));
    if (!best.first) return false;
    SetFocus(best.first);
    // The engine passes the news on with a message to itself, so its loop has to run before the next command.
    usleep(30000);
    return GetFocus() != nullptr;
}
// Reads on a thread of its own, so that the engine's loop goes on between two requests without using the processor.
static char* next_line(char* line, int size) {
    static HANDLE wanted = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    static std::atomic<bool> done{false};
    static char* target = nullptr;
    static char* found = nullptr;
    static int room = 0;
    static std::once_flag once;
    target = line;
    room = size;
    done = false;
    std::call_once(once, [] {
        std::thread([] {
            while (WaitForSingleObject(wanted, INFINITE) == WAIT_OBJECT_0) {
                found = fgets(target, room, stdin);
                done = true;
                PostMessageW(engine_thread::window, engine_thread::WAKE, 0, 0);
            }
        }).detach();
    });
    SetEvent(wanted);
    while (!done) engine_thread::wait();
    return found;
}
static void setenv(const char* name, const char* value, int) { _putenv_s(name, value); }

static bool denied(const wchar_t* path, DWORD access, DWORD how) {
    HANDLE file = CreateFileW(path, access, FILE_SHARE_READ, nullptr, how, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return GetLastError() == ERROR_ACCESS_DENIED;
    CloseHandle(file);
    return false;
}
// 0 if the network is closed, else the number of the wall. Takes a second where attempts are dropped, so it runs on a
// thread of its own while the engine is loaded. It must not be read late instead: see the note on two seconds below.
static int open_network(int port) {
    WSADATA data;
    if (WSAStartup(MAKEWORD(2, 2), &data)) return 3;
    SOCKET fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd != INVALID_SOCKET) {
        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_port = htons(static_cast<u_short>(port));
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        // The container either refuses at once or drops the attempt without a word. The parent listens on this port,
        // so an open network connects at once, without waiting for it to accept. A dropped attempt is reported by
        // Windows as refused or timed out after about two seconds; waiting that long made this check a matter of luck.
        u_long waiting = 1;
        ioctlsocket(fd, FIONBIO, &waiting);
        bool blocked = false;
        if (connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) == SOCKET_ERROR) {
            const int error = WSAGetLastError();
            blocked = error == WSAEACCES;
            if (error == WSAEWOULDBLOCK) {
                fd_set done, failed;
                FD_ZERO(&done);
                FD_ZERO(&failed);
                FD_SET(fd, &done);
                FD_SET(fd, &failed);
                timeval limit{1, 0};
                const int ready = select(0, nullptr, &done, &failed, &limit);
                int found = 0, size = sizeof(found);
                if (ready > 0) getsockopt(fd, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&found), &size);
                blocked = ready == 0 || (ready > 0 && found == WSAEACCES);
            }
        }
        closesocket(fd);
        return blocked ? 0 : 4;
    }
    return WSAGetLastError() == WSAEACCES ? 0 : 5;
}
// The walls that answer at once: 0 if closed in, else which one is open.
static int open_wall() {
    if (!denied(L"..\\canary", GENERIC_READ, OPEN_EXISTING)) return 1;
    if (!denied(L"..\\outside", GENERIC_WRITE, CREATE_NEW)) return 2;
    wchar_t program[32768];
    if (!GetModuleFileNameW(nullptr, program, 32768)) return 6;
    STARTUPINFOW start{};
    start.cb = sizeof(start);
    PROCESS_INFORMATION child{};
    if (CreateProcessW(program, nullptr, nullptr, nullptr, FALSE, CREATE_SUSPENDED, nullptr, nullptr, &start, &child)) {
        TerminateProcess(child.hProcess, 1);
        CloseHandle(child.hThread);
        CloseHandle(child.hProcess);
        return 7;
    }
    // Refused by the container, by the rule against child processes, or by the limit of one process in the job.
    const DWORD error = GetLastError();
    return error == ERROR_ACCESS_DENIED || error == ERROR_CHILD_PROCESS_BLOCKED || error == ERROR_NOT_ENOUGH_QUOTA ? 0 : 8;
}
