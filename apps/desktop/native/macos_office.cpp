// The Mac's program and, built as a library, the Linux editor (jobs/linux_office.py).
// One app-generated document per invocation. No arbitrary paths, commands or macros from the view.
#define LOK_USE_UNSTABLE_API
#include <LibreOfficeKit/LibreOfficeKit.h>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <string>
#include <vector>
#ifdef _WIN32
#include "windows_office.hpp"
#else
#include <arpa/inet.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
static char* next_line(char* line, int size) { return fgets(line, size, stdin); }
#endif
#include "macos_live.hpp"

#ifdef _WIN32
static const char PROGRAMS[] = "\\program";
#elif defined(__APPLE__)
static const char PROGRAMS[] = "/Resources", MERGED[] = "/Frameworks/libmergedlo.dylib";
#else
static const char PROGRAMS[] = "/program", MERGED[] = "/program/libmergedlo.so";
#endif

#ifndef _WIN32
static bool refused(int result) {
    return result == -1 && (errno == EPERM || errno == EACCES);
}
static bool isolated(int port) {
    if (!refused(open("../canary", O_RDONLY)) ||
        !refused(open("../outside", O_WRONLY | O_CREAT | O_EXCL, 0600))) return false;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd >= 0) {
        sockaddr_in addr{};
        addr.sin_family = AF_INET;
        addr.sin_port = htons(port);
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        bool blocked = refused(connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)));
        close(fd);
        if (!blocked) return false;
    } else if (!refused(fd)) return false;
    pid_t child = fork();
    if (!child) _exit(1);
    return refused(child);
}
#endif

#ifdef _WIN32
extern "C" __declspec(dllexport) int ioai_office(int argc, char **argv) {
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
    alarm(40);
    if (argc != 7) return 2;
#ifndef IOAI_DIAGNOSIS  // Only the developer's comparison build leaves this out.
    if (const int wall = open_wall()) return 40 + wall;
    auto network = std::async(std::launch::async, open_network, atoi(argv[3]));
#endif
#else
int main(int argc, char **argv) {
    alarm(40);
    if (argc != 7 || !isolated(atoi(argv[3]))) return 2;
#endif
    const int kind = atoi(argv[4]), page = atoi(argv[5]);
    if (kind < 0 || kind > 2 || page < 0 || page >= 30) return 3;
    const char* inputs[] = {"input.docx", "input.ods", "input.odp"};
    const char* formats[] = {"docx", "xlsx", "pptx"};
    const std::string bundle(argv[1]), base(argv[2]), resources = bundle + PROGRAMS;
#ifdef _WIN32
    setenv("URE_BOOTSTRAP", ("vnd.sun.star.pathname:" + resources + "\\fundamental.ini").c_str(), 1);
#else
    setenv("URE_BOOTSTRAP", ("vnd.sun.star.pathname:" + resources + "/fundamentalrc").c_str(), 1);
#endif
    setenv("SAL_USE_VCLPLUGIN", "svp", 1);
    setenv("SAL_DISABLE_OPENCL", "1", 1);
#ifdef _WIN32
    wchar_t folder[MAX_PATH];
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, resources.c_str(), -1, folder, MAX_PATH)) return 4;
    SetDllDirectoryW(folder);
    stage("load the engine");
    auto lib = LoadLibraryExW((std::wstring(folder) + L"\\mergedlo.dll").c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!lib) return 4;
    stage("library loaded");
#else
    auto lib = dlopen((bundle + MERGED).c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!lib) return 4;
#endif
    using Hook = LibreOfficeKit* (*)(const char*, const char*);
#ifdef _WIN32
    auto hook = reinterpret_cast<Hook>(GetProcAddress(lib, "libreofficekit_hook_2"));
#else
    auto hook = reinterpret_cast<Hook>(dlsym(lib, "libreofficekit_hook_2"));
#endif
    if (!hook) return 5;
    auto kit = hook(resources.c_str(), (base + "/profile").c_str());
    if (!kit) return 6;
#ifdef _WIN32
    stage("engine ready");
#ifndef IOAI_DIAGNOSIS
    if (const int wall = network.get()) leave(40 + wall);  // before any document is opened
#endif
#endif
    auto work = [&]() -> int {
    auto load = [&](std::string name) {
        auto doc = kit->pClass->documentLoad(kit, (base + "/" + name).c_str());
        if (!doc || !LIBREOFFICEKIT_HAS_MEMBER(LibreOfficeKitDocumentClass, paste, doc->pClass->nSize)
            || doc->pClass->getDocumentType(doc) != kind) {
#ifdef _WIN32
            leave(7);
#else
            exit(7);
#endif
        }
        doc->pClass->initializeForRendering(doc, "{}");
#ifdef _WIN32
        stage(name.c_str());
#endif
        return doc;
    };
    const std::string mode(argv[6]);
    const char* open_formats[] = {"odt", "ods", "odp"};
    const bool resume = mode == "resume-live" || mode == "resume-open" || (mode == "resume-rtf" && kind == 0);
    const std::string kept = mode == "resume-open" ? open_formats[kind] : mode == "resume-rtf" ? "rtf" : formats[kind];
    auto doc = load(resume ? "saved." + kept : std::string(inputs[kind]));
    if (resume || std::string(argv[6]) == "live") {
        if (kind == 2 && page < doc->pClass->getParts(doc)) doc->pClass->setPart(doc, page);
        int result = interactive(doc,base,kind,formats[kind]);
#ifdef _WIN32
        leave(result);
#endif
        doc->pClass->destroy(doc);
        kit->pClass->destroy(kit);
        return result;
    }
    const auto output = std::string("output.") + formats[kind];
#if defined(_WIN32) && defined(IOAI_DIAGNOSIS)
    const bool focused = focus_document();
    const bool typed = doc->pClass->paste(doc, "text/plain;charset=utf-8", "typed here", 10);
    usleep(50000);
    fprintf(stderr, "focus %d, typed %d\n", focused, typed);
#endif
    if (!doc->pClass->saveAs(doc, (base + "/" + output).c_str(), formats[kind], nullptr)) return 8;
#ifdef _WIN32
    stage("saved");
#endif
    doc->pClass->destroy(doc);
    doc = load(output);
    auto api = doc->pClass;
    if (kind == 2) {
        if (page >= api->getParts(doc)) return 9;
        api->setPart(doc, page);
    }
    if (std::string(argv[6]) == "pdf" &&
        !api->saveAs(doc, (base + "/output.pdf").c_str(), "pdf", nullptr)) return 10;
    long w = 0, h = 0;
    api->getDocumentSize(doc, &w, &h);
    if (w <= 0 || h <= 0 || api->getTileMode(doc) != 1) return 11;
    int height = kind == 0 ? 1230 : kind == 1 ? 720 : 540;
    std::vector<unsigned char> pixels(960 * height * 4);
    api->paintTile(doc, pixels.data(), 960, height, 0, 0, kind == 2 ? w : 12808,
                   kind == 2 ? h : kind == 1 ? 9606 : 16408);
#ifdef _WIN32
    if (kind == 0) clear_surroundings(pixels, 960);
#endif
#if defined(_WIN32) && defined(IOAI_DIAGNOSIS)
    // On Windows a worksheet is drawn black. Which request draws it? Counted: pixels that are not black.
    if (kind == 1) {
        auto count = [&](const char* name, int width, int lines, const std::function<void(unsigned char*)>& paint) {
            std::vector<unsigned char> found(size_t(width) * lines * 4);
            paint(found.data());
            size_t lit = 0;
            for (size_t i = 0; i < found.size(); i += 4) lit += found[i] || found[i + 1] || found[i + 2];
            printf("%s: %zu of %d pixels are not black\n", name, lit, width * lines);
            fflush(stdout);
        };
        printf("document %ld x %ld twips\n", w, h);
        count("again", 960, 720, [&](auto* to) { api->paintTile(doc, to, 960, 720, 0, 0, 12808, 9606); });
        count("15 twips to a pixel", 960, 720, [&](auto* to) { api->paintTile(doc, to, 960, 720, 0, 0, 14400, 10800); });
        count("square tile", 256, 256, [&](auto* to) { api->paintTile(doc, to, 256, 256, 0, 0, 3840, 3840); });
        count("four times the pixels", 1920, 1440, [&](auto* to) { api->paintTile(doc, to, 1920, 1440, 0, 0, 12808, 9606); });
        count("by part", 960, 720, [&](auto* to) { api->paintPartTile(doc, to, 0, 0, 960, 720, 0, 0, 12808, 9606); });
        api->setClientVisibleArea(doc, 0, 0, 12808, 9606);
        count("with a visible area", 960, 720, [&](auto* to) { api->paintTile(doc, to, 960, 720, 0, 0, 12808, 9606); });
        api->setClientZoom(doc, 960, 720, 12808, 9606);
        count("with a zoom", 960, 720, [&](auto* to) { api->paintTile(doc, to, 960, 720, 0, 0, 12808, 9606); });
    }
#endif
    auto file = fopen("page.raw", "wbx");
    if (!file || fwrite(pixels.data(), 1, pixels.size(), file) != pixels.size() || fclose(file)) return 12;
#ifdef _WIN32
    leave(0);
#endif
    api->destroy(doc);
    kit->pClass->destroy(kit);
    return 0;
    };
#ifdef _WIN32
    return engine_thread::perform(work);
#else
    return work();
#endif
}
