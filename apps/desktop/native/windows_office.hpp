// What the editor library needs on Windows in place of the POSIX calls: a deadline, short waits and the check of the walls.
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <atomic>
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
// The engine leaves the surroundings of a Writer page unpainted, and its Windows drawing gives those as black. The page
// shows its own colour there. Cleared from each side of a line up to the first pixel that is not pure black.
static void clear_surroundings(std::vector<unsigned char>& pixels, int width) {
    const auto black = [](const unsigned char* at) { return !at[0] && !at[1] && !at[2] && at[3] == 255; };
    for (size_t line = 0; line + size_t(width) * 4 <= pixels.size(); line += size_t(width) * 4) {
        unsigned char *from = pixels.data() + line, *to = from + (size_t(width) - 1) * 4;
        for (; from <= to && black(from); from += 4) from[3] = 0;
        for (; to > from && black(to); to -= 4) to[3] = 0;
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
