// Developer-only probe. Fixed synthetic inputs in a new private working directory.
#define LOK_USE_UNSTABLE_API
#include <LibreOfficeKit/LibreOfficeKit.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <string>
#include <vector>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    const std::string bundle(argv[1]), base(argv[2]);
    const std::string resources = bundle + "/Resources";
    setenv("URE_BOOTSTRAP", ("vnd.sun.star.pathname:" + resources + "/fundamentalrc").c_str(), 1);
    setenv("SAL_USE_VCLPLUGIN", "svp", 1);
    setenv("SAL_DISABLE_OPENCL", "1", 1);
    alarm(45);
    auto lib = dlopen((bundle + "/Frameworks/libmergedlo.dylib").c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!lib) { fprintf(stderr, "%s\n", dlerror()); return 3; }
    using Hook = LibreOfficeKit* (*)(const char*, const char*);
    auto hook = reinterpret_cast<Hook>(dlsym(lib, "libreofficekit_hook_2"));
    if (!hook) return 4;
    fprintf(stderr, "hook found\n");
    auto kit = hook(resources.c_str(), (base + "/profile").c_str());
    if (!kit) return 5;
    fprintf(stderr, "kit initialized\n");
    auto load = [&](const std::string &name) {
        auto doc = kit->pClass->documentLoad(kit, (base + "/" + name).c_str());
        if (!doc) { fprintf(stderr, "load failed %s\n", kit->pClass->getError(kit)); exit(6); }
        auto api = doc->pClass;
        if (!LIBREOFFICEKIT_HAS_MEMBER(LibreOfficeKitDocumentClass, paste, api->nSize)) exit(7);
        api->initializeForRendering(doc, "{}");
        fprintf(stderr, "%s type=%d parts=%d\n", name.c_str(), api->getDocumentType(doc), api->getParts(doc));
        return doc;
    };
    auto render = [](LibreOfficeKitDocument *doc, const char *name) {
        auto api = doc->pClass;
        long w = 0, h = 0;
        api->getDocumentSize(doc, &w, &h);
        fprintf(stderr, "size=%ldx%ld mode=%d\n", w, h, api->getTileMode(doc));
        if (w <= 0 || h <= 0) exit(8);
        if (api->getTileMode(doc) != 1) exit(13);
        std::vector<unsigned char> pixels(1000 * 600 * 4);
        api->paintTile(doc, pixels.data(), 1000, 600, 0, 0, 12500, 7500);
        auto file = fopen(name, "wbx");
        if (!file || fwrite(pixels.data(), 1, pixels.size(), file) != pixels.size()) exit(9);
        fclose(file);
    };
    auto slides = load("input.odp");
    if (!slides->pClass->saveAs(slides, (base + "/input.pptx").c_str(), "pptx", nullptr)) return 12;
    slides->pClass->destroy(slides);
    auto writer = load("input.docx");
    const char *text = "English edit | हिन्दी परीक्षण ";
    auto api = writer->pClass;
    if (!api->paste(writer, "text/plain;charset=utf-8", text, strlen(text))) return 10;
    if (!api->saveAs(writer, (base + "/edited.docx").c_str(), "docx", nullptr)) return 11;
    api->destroy(writer);
    auto reopened = load("edited.docx");
    render(reopened, "writer.raw");
    reopened->pClass->destroy(reopened);
    for (auto extension : {"xlsx", "pptx"}) {
        auto document = load(std::string("input.") + extension);
        render(document, (std::string(extension) + ".raw").c_str());
        document->pClass->destroy(document);
    }
    kit->pClass->destroy(kit);
}
