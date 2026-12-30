// One private, app-generated document. Only numeric input, plain paste, sanitized PNG
// and fixed dispatches travel over the parent's anonymous pipes.
#include <mutex>
#include <cstring>
#include <array>
#include <map>

struct LiveCursor {
    std::mutex lock;
    std::array<int,4> caret{}, selection{};
    static void changed(int type, const char* payload, void* data) {
        if (!payload || (type != 1 && type != 2 && type != 17 && type != 6)) return;
        auto& state = *static_cast<LiveCursor*>(data);
        std::lock_guard<std::mutex> guard(state.lock);
        auto& box = (type == 2 || type == 6) ? state.selection : state.caret;
        if (sscanf(payload, "%d, %d, %d, %d", &box[0], &box[1], &box[2], &box[3]) != 4) box.fill(0);
    }
};

static int interactive(LibreOfficeKitDocument* doc, const std::string& base, int kind, const char* format) {
    auto api = doc->pClass;
    LiveCursor cursor;
    api->registerCallback(doc, LiveCursor::changed, &cursor);
    static const std::map<std::string, std::string> commands = {
        {"copy","Copy"},{"cut","Cut"},{"paste","Paste"},
        {"undo","Undo"},{"redo","Redo"},{"all","SelectAll"},{"bold","Bold"},{"italic","Italic"},
        {"underline","Underline"},{"left","LeftPara"},{"center","CenterPara"},{"right","RightPara"},
        {"justify","JustifyPara"},{"bullets","DefaultBullet"},{"numbers","DefaultNumbering"},
        {"table","InsertTable"},{"font","CharFontName"},{"size","FontHeight"},{"color","Color"},
        {"sortup","SortAscending"},{"sortdown","SortDescending"},{"filter","DataFilterAutoFilter"},
        {"chart","InsertObjectChart"},{"percent","NumberFormatPercent"},{"currency","NumberFormatCurrency"},{"merge","ToggleMergeCells"},
        {"newslide","InsertPage"},{"duplicate","DuplicatePage"},{"delete","DeletePage"},
        {"superscript","SuperScript"},{"subscript","SubScript"},{"clearformat","ResetAttributes"},
        {"indent","IncrementIndent"},{"outdent","DecrementIndent"},{"single","SpacePara1"},
        {"double","SpacePara2"},{"pagebreak","InsertPagebreak"},{"wrap","WrapText"},
        {"decimalup","NumberFormatIncDecimals"},{"decimaldown","NumberFormatDecDecimals"},
        {"dateformat","NumberFormatDate"},{"front","BringToFront"},{"back","SendToBack"},
        {"find","ExecuteSearch"},{"replace","ExecuteSearch"},{"style","StyleApply"},{"paper","AttributePageSize"},
        {"up","MovePageUp"},{"down","MovePageDown"},
        {"layout","AssignLayout"},{"strike","Strikeout"}
    };
    char line[256];
    const int width = 960;
    int height = kind == 0 ? 1230 : kind == 1 ? 720 : 540;
    std::vector<unsigned char> pixels(width * height * 4);
    int offset = 0, horizontal = 0, pageHeight = 16408;
    for (;;) {
        alarm(0);
        if (!fgets(line, sizeof(line), stdin)) break;
        alarm(35);
        char token[24] = {};
        int a=0, b=0, c=0, d=0, size=0;
        if (sscanf(line, "%23s %d %d %d %d %d", token, &a,&b,&c,&d,&size) != 6 ||
            size < 0 || size > 4194304) return 20;
        std::string op(token), body(size, ' ');
        if (size && fread(body.data(),1,size,stdin)!=static_cast<size_t>(size)) return 21;
        bool ok = true;
        if (op=="stop") break;
        if (op=="text" || op=="image") {
            ok = api->paste(doc, op=="image" ? "image/png" : "text/plain;charset=utf-8",body.data(),body.size());
        } else if (op=="key") {
            api->postKeyEvent(doc,0,0,a);
            api->postKeyEvent(doc,1,0,a);
        } else if (op=="click" || op=="drag") {
            int count = op=="click" ? c : 1;
            api->postMouseEvent(doc,0,a+horizontal,b+offset,count,1,0);
            if (op=="drag") api->postMouseEvent(doc,2,c+horizontal,d+offset,1,1,0);
            api->postMouseEvent(doc,1,(op=="drag"?c:a)+horizontal,(op=="drag"?d:b)+offset,count,1,0);
        } else if (op=="part") {
            if (kind==2 && a>=0 && a<api->getParts(doc)) api->setPart(doc,a);
            else if (kind==0 && a>=0 && a<100) offset = a*pageHeight;
            else if (kind==1 && a>=0 && a<14 && b>=0 && b<5) {
                offset = a*9690;
                horizontal = b*13590;
            }
            else ok=false;
        } else if (op=="save" || op=="pdf") {
            const char* ext = op=="pdf" ? "pdf" : format;
            ok = api->saveAs(doc, (base+"/export."+ext).c_str(),ext,nullptr);
        } else if (commands.count(op)) {
            std::string command = commands.at(op);
            if (kind==1 && op=="left") command="AlignLeft";
            if (kind==1 && op=="center") command="AlignHorizontalCenter";
            if (kind==1 && op=="right") command="AlignRight";
            api->postUnoCommand(doc, (".uno:"+command).c_str(),size?body.c_str():nullptr,false);
        } else if (op!="view") return 22;
        // Dispatches are processed by LOK's event loop on a separate thread.
        usleep(24000);
        long w=0,h=0;
        api->getDocumentSize(doc,&w,&h);
        if (w<=0 || h<=0 || api->getTileMode(doc)!=1) return 23;
        if (kind==0) {
            char* rects = api->getPartPageRectangles(doc);
            int x=0, y=0, pw=0, ph=0;
            if (rects && sscanf(rects, "%d, %d, %d, %d", &x,&y,&pw,&ph)==4 &&
                ph>10000 && ph<20000 && y>=0 && y<1000) {
                int page = offset/pageHeight;
                pageHeight = ph+2*y;
                offset = page*pageHeight;
            }
            free(rects);
        }
        const int tw = kind==1 ? 13590 : w, th = kind==2 ? h : kind==1 ? 9690 : pageHeight;
        if (kind==0 && offset+10>=h) offset=0;
        api->paintTile(doc,pixels.data(),width,height,horizontal,offset,tw,th);
        const int parts=api->getParts(doc), part=api->getPart(doc);
        std::string headers;
        if (kind == 1) {
            const std::string query = ".uno:ViewRowColumnHeaders?x="+std::to_string(horizontal)+
                "&y="+std::to_string(offset)+"&width=13590&height=9690";
            char* json = api->getCommandValues(doc,query.c_str());
            if (json) {
                if (strlen(json)<32768) headers=json;
                free(json);
            }
        }
        {
            std::lock_guard<std::mutex> guard(cursor.lock);
            printf("tile %d %d %d %d %d %d %ld",ok,tw,th,offset,parts,part,h);
            for (auto box : {cursor.caret,cursor.selection}) printf(" %d %d %d %d",box[0],box[1],box[2],box[3]);
        }
        printf(" %d %zu\n",horizontal,headers.size());
        if (!headers.empty()) fwrite(headers.data(),1,headers.size(),stdout);
        if (fwrite(pixels.data(),1,pixels.size(),stdout)!=pixels.size() || fflush(stdout)) return 24;
    }
    api->registerCallback(doc,nullptr,nullptr);
    return 0;
}
