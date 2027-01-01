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
static void usleep(unsigned microseconds) { Sleep((microseconds + 999) / 1000); }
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
        const bool blocked = connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) == SOCKET_ERROR
            && WSAGetLastError() == WSAEACCES;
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
    return GetLastError() == ERROR_ACCESS_DENIED ? 0 : 8;
}
