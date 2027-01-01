// What the editor library needs on Windows in place of the POSIX calls: a deadline, short waits and the check of the walls.
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <atomic>
#include <thread>

static std::atomic<unsigned long long> deadline{0};
// Ends the process if one request takes too long, as alarm(2) does.
static void alarm(unsigned seconds) {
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
// The engine has a thread of its own. Messages for this one are still handled, so that nothing waits for it.
static void usleep(unsigned microseconds) {
    const auto end = GetTickCount64() + (microseconds + 999) / 1000;
    for (;;) {
        MSG message;
        while (GetTickCount64() < end && PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE)) {
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
        const auto now = GetTickCount64();
        if (now >= end) return;
        MsgWaitForMultipleObjects(0, nullptr, FALSE, static_cast<DWORD>(end - now), QS_ALLINPUT);
    }
}
// The work is written and this process belongs to one document: the engine's own shutdown is not needed.
[[noreturn]] static void leave(int code) {
    fflush(stdout);
    TerminateProcess(GetCurrentProcess(), static_cast<UINT>(code));
    for (;;) Sleep(1000);
}
#ifdef IOAI_DIAGNOSIS
static void stage(const char* name) { fprintf(stderr, "[%llu] %s\n", GetTickCount64(), name); fflush(stderr); }
#else
static void stage(const char*) {}
#endif
static void setenv(const char* name, const char* value, int) { _putenv_s(name, value); }

static bool denied(const wchar_t* path, DWORD access, DWORD how) {
    HANDLE file = CreateFileW(path, access, FILE_SHARE_READ, nullptr, how, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return GetLastError() == ERROR_ACCESS_DENIED;
    CloseHandle(file);
    return false;
}
// 0 if closed in, else which wall is open.
static int open_wall(int port) {
    if (!denied(L"..\\canary", GENERIC_READ, OPEN_EXISTING)) return 1;
    if (!denied(L"..\\outside", GENERIC_WRITE, CREATE_NEW)) return 2;
    WSADATA data;
    if (WSAStartup(MAKEWORD(2, 2), &data)) return 3;
    SOCKET fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd != INVALID_SOCKET) {
        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_port = htons(static_cast<u_short>(port));
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        // The container either refuses at once or drops the attempt without a word. The parent listens on this port,
        // so a connection, or any other answer such as "nobody listens", means that the network can be reached.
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
                timeval limit{2, 0};
                const int ready = select(0, nullptr, &done, &failed, &limit);
                int found = 0, size = sizeof(found);
                if (ready > 0) getsockopt(fd, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&found), &size);
                blocked = ready == 0 || (ready > 0 && found == WSAEACCES);
            }
        }
        closesocket(fd);
        if (!blocked) return 4;
    } else if (WSAGetLastError() != WSAEACCES) return 5;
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
