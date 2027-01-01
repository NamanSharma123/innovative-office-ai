// The Mac's program and, built as a library, the Linux editor (jobs/linux_office.py).
// One app-generated document per invocation. No arbitrary paths, commands or macros from the view.
#define LOK_USE_UNSTABLE_API
#include <LibreOfficeKit/LibreOfficeKit.h>
#include <arpa/inet.h>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <dlfcn.h>
#include <fcntl.h>
#include <string>
#include <sys/socket.h>
#include <unistd.h>
#include <vector>
#include "macos_live.hpp"

#ifdef __APPLE__
static const char PROGRAMS[] = "/Resources", MERGED[] = "/Frameworks/libmergedlo.dylib";
#else
static const char PROGRAMS[] = "/program", MERGED[] = "/program/libmergedlo.so";
#endif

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

int main(int argc, char **argv) {
    alarm(40);
    if (argc != 7 || !isolated(atoi(argv[3]))) return 2;
    const int kind = atoi(argv[4]), page = atoi(argv[5]);
    if (kind < 0 || kind > 2 || page < 0 || page >= 30) return 3;
    const char* inputs[] = {"input.docx", "input.ods", "input.odp"};
    const char* formats[] = {"docx", "xlsx", "pptx"};
    const std::string bundle(argv[1]), base(argv[2]), resources = bundle + PROGRAMS;
    setenv("URE_BOOTSTRAP", ("vnd.sun.star.pathname:" + resources + "/fundamentalrc").c_str(), 1);
    setenv("SAL_USE_VCLPLUGIN", "svp", 1);
    setenv("SAL_DISABLE_OPENCL", "1", 1);
    auto lib = dlopen((bundle + MERGED).c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!lib) return 4;
    using Hook = LibreOfficeKit* (*)(const char*, const char*);
    auto hook = reinterpret_cast<Hook>(dlsym(lib, "libreofficekit_hook_2"));
    if (!hook) return 5;
    auto kit = hook(resources.c_str(), (base + "/profile").c_str());
    if (!kit) return 6;
    auto load = [&](std::string name) {
        auto doc = kit->pClass->documentLoad(kit, (base + "/" + name).c_str());
        if (!doc || !LIBREOFFICEKIT_HAS_MEMBER(LibreOfficeKitDocumentClass, paste, doc->pClass->nSize)
            || doc->pClass->getDocumentType(doc) != kind) exit(7);
        doc->pClass->initializeForRendering(doc, "{}");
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
        doc->pClass->destroy(doc);
        kit->pClass->destroy(kit);
        return result;
    }
    const auto output = std::string("output.") + formats[kind];
    if (!doc->pClass->saveAs(doc, (base + "/" + output).c_str(), formats[kind], nullptr)) return 8;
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
    auto file = fopen("page.raw", "wbx");
    if (!file || fwrite(pixels.data(), 1, pixels.size(), file) != pixels.size() || fclose(file)) return 12;
    api->destroy(doc);
    kit->pClass->destroy(kit);
}
