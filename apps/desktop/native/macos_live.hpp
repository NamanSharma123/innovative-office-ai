// One private, app-generated document. Only numeric input, plain paste, sanitized PNG
// and fixed dispatches travel over the parent's anonymous pipes.
#include <mutex>
#include <cstring>
#include <array>
#include <map>
#include <sstream>

struct LiveCursor {
    std::mutex lock;
    std::array<int,4> caret{}, selection{};
    std::map<std::string,std::string> fields;
    std::string snapshot() {
        std::lock_guard<std::mutex> guard(lock);
        std::string result;
        for (const auto& field : fields) {
            result += field.first; result += '\0'; result += field.second; result += '\0';
        }
        return result;
    }
    static void changed(int type, const char* payload, void* data) {
        if (!payload || (type != 1 && type != 2 && type != 17 && type != 6 && type != 8 && type != 12 && type != 15 && type != 19 && type != 34 && type != 39)) return;
        auto& state = *static_cast<LiveCursor*>(data);
        std::lock_guard<std::mutex> guard(state.lock);
        if (type == 19) {
            state.fields["cell"] = strlen(payload)<=8192 ? payload : "";
            return;
        }
        if (type == 34) {
            state.fields["address"] = strlen(payload)<=40 ? payload : "";
            return;
        }
        if (type == 12 || type == 15) {
            state.fields["search"] = type == 12 ? "none" : "found";
            return;
        }
        if (type == 39) {
            // "com.sun.star.text.TextDocument Table": only the short context name is kept.
            const char* name = strrchr(payload, ' ');
            state.fields["context"] = name && strlen(name) < 24 ? name + 1 : "";
            return;
        }
        if (type == 8) {
            if (strncmp(payload, ".uno:", 5) || strlen(payload)>150) return;
            const std::string entry(payload+5);
            const auto eq = entry.find('=');
            if (eq==std::string::npos) return;
            static const std::map<std::string,std::string> supported = {
                {"Bold","bold"},{"Italic","italic"},{"Underline","underline"},{"Strikeout","strike"},
                {"SuperScript","superscript"},{"SubScript","subscript"},{"CharFontName","family"},
                {"FontHeight","size"},{"StyleApply","style"},{"WrapText","wrap"},
                {"LeftPara","left"},{"CenterPara","center"},{"RightPara","right"},{"JustifyPara","justify"},
                {"AlignLeft","cellLeft"},{"AlignHorizontalCenter","cellCenter"},{"AlignRight","cellRight"},
                {"DefaultBullet","bullets"},{"DefaultNumbering","numbers"},
                {"StateWordCount","words"},{"StateTableCell","summary"},{"TrackChanges","track"},
                {"ControlCodes","marks"},{"FreezePanes","freeze"},{"SpacePara1","single"},
                {"SpacePara15","onehalf"},{"SpacePara2","double"},
                {"Cut","cancut"},{"Undo","canundo"},{"Redo","canredo"},{"FormatGroup","cangroup"},
                {"FormatUngroup","canungroup"},{"AlignTop","top"},{"AlignVCenter","middle"},{"AlignBottom","bottom"}
            };
            const auto item = supported.find(entry.substr(0,eq));
            if (item!=supported.end()) state.fields[item->second]=entry.substr(eq+1);
            return;
        }
        auto& box = (type == 2 || type == 6) ? state.selection : state.caret;
        if (sscanf(payload, "%d, %d, %d, %d", &box[0], &box[1], &box[2], &box[3]) != 4) box.fill(0);
    }
};

static int interactive(LibreOfficeKitDocument* doc, const std::string& base, int kind, const char* format) {
    auto api = doc->pClass;
    LiveCursor cursor;
    api->registerCallback(doc, LiveCursor::changed, &cursor);
    static const std::map<std::string, std::string> commands = {
        {"addsheet","Insert"},{"addrow","InsertRowsAfter"},{"addcolumn","InsertColumnsAfter"},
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
        {"layout","AssignLayout"},{"strike","Strikeout"},
        {"highlight","CharBackColor"},{"upper","ChangeCaseToUpper"},{"lower","ChangeCaseToLower"},
        {"titlecase","ChangeCaseToTitleCase"},{"onehalf","SpacePara15"},
        {"paragraphmore","ParaspaceIncrease"},{"paragraphless","ParaspaceDecrease"},
        {"columns","PageColumnType"},
        {"header","InsertPageHeader"},{"footer","InsertPageFooter"},
        {"pagenumber","InsertPageNumberField"},{"pagecount","InsertPageCountField"},
        {"footnote","InsertFootnote"},{"endnote","InsertEndnote"},{"comment","InsertAnnotation"},
        {"track","TrackChanges"},{"accept","AcceptAllTrackedChanges"},{"reject","RejectAllTrackedChanges"},
        {"marks","ControlCodes"},{"watermark","Watermark"},
        {"rowabove","InsertRowsBefore"},{"columnleft","InsertColumnsBefore"},
        {"deleterow","DeleteRows"},{"deletecolumn","DeleteColumns"},{"deletetable","DeleteTable"},
        {"rectangle","BasicShapes.rectangle"},{"ellipse","BasicShapes.ellipse"},
        {"arrow","ArrowShapes.right-arrow"},{"star","StarShapes.star5"},{"line","Line"},{"textbox","Text"},
        {"fill","BackgroundColor"},{"borders","SetBorderStyle"},{"thousands","NumberFormatThousands"},
        {"general","NumberFormatStandard"},{"freeze","FreezePanes"},{"clearcells","ClearContents"},
        {"fitcolumns","SetOptimalColumnWidthDirect"},{"top","AlignTop"},{"middle","AlignVCenter"},
        {"bottom","AlignBottom"},{"renamesheet","RenameTable"},{"removesheet","Remove"},{"copysheet","DuplicateSheet"},
        {"objectleft","ObjectAlignLeft"},{"objectcenter","AlignCenter"},{"objectright","ObjectAlignRight"},
        {"group","FormatGroup"},{"ungroup","FormatUngroup"},{"shapefill","FillColor"},
        {"slidesize","AttributePageSize"},
        {"spacing","Spacing"},{"shade","BackgroundColor"},{"demote","DecrementLevel"},{"promote","IncrementLevel"},
        {"link","SetHyperlink"},{"section","InsertBreak"},{"columnsection","InsertSection"},{"painter","FormatPaintbrush"},
        {"mark","InsertBookmark"},{"updateindex","UpdateAllIndexes"},
        {"goto","GoToCell"},{"formula","EnterString"},{"rowheight","RowHeight"},{"colwidth","ColumnWidth"},
        {"fitrows","SetOptimalRowHeight"},{"timeformat","NumberFormatTime"},{"nameit","DefineName"},{"movesheet","Move"},
        {"filldown","FillDown"},{"fillright","FillRight"},{"fillseries","FillSeries"},{"autofill","AutoFill"},
        {"connector","Connector"},{"forward","Forward"},{"backward","Backward"},
        {"heart","SymbolShapes.heart"},{"smiley","SymbolShapes.smiley"},{"sun","SymbolShapes.sun"},
        {"moon","SymbolShapes.moon"},{"lightning","SymbolShapes.lightning"},{"cloud","SymbolShapes.cloud"},
        {"flower","SymbolShapes.flower"}
    };
    char line[256];
    const int width = 960;
    int height = kind == 0 ? 1230 : kind == 1 ? 720 : 540;
    std::vector<unsigned char> pixels(width * height * 4);
    int offset = 0, horizontal = 0, pageHeight = 16408;
    for (;;) {
        alarm(0);
        if (!next_line(line, sizeof(line))) break;
        alarm(35);
        char token[24] = {};
        int a=0, b=0, c=0, d=0, size=0;
        if (sscanf(line, "%23s %d %d %d %d %d", token, &a,&b,&c,&d,&size) != 6 ||
            size < 0 || size > 4194304) return 20;
        std::string op(token), body(size, ' ');
        if (size && fread(body.data(),1,size,stdin)!=static_cast<size_t>(size)) return 21;
        bool ok = true;
#ifdef _WIN32
        focus_document();
#endif
        // Objects without a place of their own are put in the middle of what the user sees.
        if (kind==0) api->setClientVisibleArea(doc,0,offset,12240,pageHeight);
        if (kind==1) api->setClientVisibleArea(doc,horizontal,offset,13590,9690);
        if (op=="stop") break;
        if (op=="find" || op=="replace") {
            std::lock_guard<std::mutex> guard(cursor.lock);
            cursor.fields.erase("search");
        }
        if (op=="selection") {
            const auto state = cursor.snapshot();
            printf("selection %zu\n",state.size());
            if (fwrite(state.data(),1,state.size(),stdout)!=state.size() || fflush(stdout)) return 24;
            continue;
        }
        if (op=="text" || op=="image") {
            ok = api->paste(doc, op=="image" ? "image/png" : "text/plain;charset=utf-8",body.data(),body.size());
        } else if (op=="cells" && kind==1) {
            // Several rows of plain text make a worksheet ask how to read them, and nothing arrives. The service
            // sends them as a table that it wrote itself, with every character of the user escaped.
            ok = api->paste(doc,"text/html",body.data(),body.size());
        } else if (op=="ink" && kind!=2) {
            // Freehand strokes "x y x y;x y ...": the same pointer events as drawing with the engine's own pen.
            std::stringstream strokes(body);
            std::string stroke;
            const std::string colour = "{\"XLineColor\":{\"type\":\"long\",\"value\":"+std::to_string(a)+"}}";
            const std::string thick = "{\"LineWidth\":{\"type\":\"long\",\"value\":"+std::to_string(b)+"}}";
            while (std::getline(strokes,stroke,';')) {
                std::stringstream numbers(stroke);
                std::vector<int> at;
                for (int n; numbers >> n;) at.push_back(n);
                if (at.size()<4 || at.size()%2) return 27;
                api->postUnoCommand(doc,".uno:Freeline_Unfilled",nullptr,false);
                usleep(30000);
                for (size_t i=0;i<at.size();i+=2)
                    api->postMouseEvent(doc,i?2:0,at[i]+horizontal,at[i+1]+offset,1,1,0);
                api->postMouseEvent(doc,1,at[at.size()-2]+horizontal,at[at.size()-1]+offset,1,1,0);
                usleep(20000);
                api->postUnoCommand(doc,".uno:XLineColor",colour.c_str(),false);
                api->postUnoCommand(doc,".uno:LineWidth",thick.c_str(),false);
                api->postKeyEvent(doc,0,0,1281);
                api->postKeyEvent(doc,1,0,1281);
                usleep(20000);
            }
            // As after Escape below: a command that comes before the engine has left the line is silently ignored.
            usleep(350000);
        } else if ((op=="equation" || op=="boxed") && kind==0) {
            // Both commands turn the selected text into the object, so the text goes in first and is selected again.
            if (op=="boxed") {
                api->postKeyEvent(doc,0,0,1280);
                api->postKeyEvent(doc,1,0,1280);
            }
            ok = api->paste(doc,"text/plain;charset=utf-8",body.data(),body.size());
            if (op=="boxed") api->postUnoCommand(doc,".uno:StartOfParaSel",nullptr,false);
            else for (int i=0;i<size;i++) {
                api->postKeyEvent(doc,0,0,1026|0x1000);
                api->postKeyEvent(doc,1,0,1026|0x1000);
            }
            usleep(60000);
            api->postUnoCommand(doc,op=="equation" ? ".uno:InsertObjectStarMath" : ".uno:InsertFrame",
                op=="equation" ? nullptr : "{\"AnchorType\":{\"type\":\"unsigned short\",\"value\":0},"
                "\"Size.Width\":{\"type\":\"long\",\"value\":6000},\"Size.Height\":{\"type\":\"long\",\"value\":1500}}",false);
            usleep(150000);
            api->postKeyEvent(doc,0,0,1281);
            api->postKeyEvent(doc,1,0,1281);
            usleep(350000);
        } else if (op=="top" && kind==0) {
            offset=0;
            api->postUnoCommand(doc,".uno:GoToStartOfDoc",nullptr,false);
        } else if (op=="key") {
            bool shape = false;
            {
                std::lock_guard<std::mutex> guard(cursor.lock);
                const auto context = cursor.fields.find("context");
                shape = context!=cursor.fields.end() && context->second.compare(0,4,"Draw")==0;
            }
            api->postKeyEvent(doc,0,0,a);
            api->postKeyEvent(doc,1,0,a);
            // Until the engine has left the shape it silently ignores commands such as inserting a table.
            if (a==1281 && shape) usleep(350000);
        } else if (op=="click" || op=="drag") {
            int count = op=="click" ? c : 1;
            api->postMouseEvent(doc,0,a+horizontal,b+offset,count,1,0);
            if (op=="drag") api->postMouseEvent(doc,2,c+horizontal,d+offset,1,1,0);
            api->postMouseEvent(doc,1,(op=="drag"?c:a)+horizontal,(op=="drag"?d:b)+offset,count,1,0);
        } else if ((op=="toheader" || op=="tofooter") && kind==0) {
            // The engine's own jump commands do nothing here, so place the caret in the page margin as a person would.
            const int y = op=="toheader" ? offset+1700 : offset+pageHeight-1284;
            api->postMouseEvent(doc,0,4000,y,1,1,0);
            api->postMouseEvent(doc,1,4000,y,1,1,0);
        } else if (op=="sheet" && kind==1) {
            if (a<0 || a>=api->getParts(doc)) ok=false;
            else {
                offset=horizontal=0;
                api->setPart(doc,a);
            }
        } else if (op=="part") {
            if (kind==2 && a>=0 && a<api->getParts(doc)) api->setPart(doc,a);
            else if (kind==0 && a>=0 && a<100) offset = a*pageHeight;
            else if (kind==1 && a>=0 && a<400 && b>=0 && b<60 && c>=0 && c<9690 && d>=0 && d<13590) {
                // A screen of the worksheet, and how far into it: scrolling is not tied to whole screens.
                offset = a*9690+c;
                horizontal = b*13590+d;
            }
            else ok=false;
        } else if (op=="peek" && kind==1) {
            if (a<0 || a>=400 || b<0 || b>=60) ok=false;
        } else if (op=="export") {
            static const char* others[3][3] = {{"odt","rtf","txt"},{"ods","csv",nullptr},{"odp",nullptr,nullptr}};
            const char* ext = a>=0 && a<3 ? others[kind][a] : nullptr;
            // Comma, quotation mark, UTF-8, and the worksheet in view.
            const std::string csv = "44,34,76,1,,0,false,true,false,false,false,"+std::to_string(api->getPart(doc)+1);
            const bool plain = ext && !strcmp(ext,"txt"), comma = ext && !strcmp(ext,"csv");
            ok = ext && api->saveAs(doc,(base+"/export."+ext).c_str(),ext,plain ? "UTF8" : comma ? csv.c_str() : nullptr);
        } else if (op=="save" || op=="pdf") {
            const char* ext = op=="pdf" ? "pdf" : format;
            ok = api->saveAs(doc, (base+"/export."+ext).c_str(),ext,nullptr);
        } else if (commands.count(op)) {
            std::string command = commands.at(op);
            if (kind==1 && op=="left") command="AlignLeft";
            if (kind==1 && op=="center") command="AlignHorizontalCenter";
            if (kind==1 && op=="right") command="AlignRight";
            api->postUnoCommand(doc, (".uno:"+command).c_str(),size?body.c_str():nullptr,false);
        } else if (op!="view" && op!="sharp") return 22;
        if (op=="addsheet") offset=horizontal=0;
        // Dispatches are processed by LOK's event loop on a separate thread.
        // A new page size needs a full layout before its measurements are true.
        usleep(op=="paper" || op=="slidesize" ? 200000 : 24000);
        if (op=="goto" || op=="find") {
            // The part of the document that holds the found place comes into view.
            usleep(80000);
            std::lock_guard<std::mutex> guard(cursor.lock);
            const auto& at = kind==0 && cursor.selection[3]>0 ? cursor.selection : cursor.caret;
            if (kind==0 && at[3]>0) offset=at[1]/pageHeight*pageHeight;
            if (kind==1 && at[3]>0) { offset=at[1]/9690*9690; horizontal=at[0]/13590*13590; }
        }
        if (kind!=2 && (op=="text" || op=="cells" || op=="undo" || op=="redo" || (op=="key" && a!=1281))) {
            // Typing and moving keep the caret or the chosen cell in view, also after the user looked elsewhere.
            if (size>500) usleep(120000);
            std::lock_guard<std::mutex> guard(cursor.lock);
            const auto& at = cursor.caret;
            if (kind==0 && at[3]>0) offset=at[1]/pageHeight*pageHeight;
            if (kind==1 && at[3]>0) {
                if (at[1]<offset) offset=at[1];
                else if (at[1]+at[3]>offset+9690) offset=at[3]<9690 ? at[1]+at[3]-9690 : at[1];
                if (at[0]<horizontal) horizontal=at[0];
                else if (at[0]+at[2]>horizontal+13590) horizontal=at[2]<13590 ? at[0]+at[2]-13590 : at[0];
            }
        }
        // A look at another part of the worksheet leaves the main view where it is.
        const int down = op=="peek" ? a*9690 : offset, across = op=="peek" ? b*13590 : horizontal;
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
        // Twice the pixels for a high-density screen, only when asked: the size of the reply doubles each way.
        const int scale = op=="sharp" ? 2 : 1;
        pixels.assign(size_t(width)*scale*height*scale*4,0);
        api->paintTile(doc,pixels.data(),width*scale,height*scale,across,op=="peek"?down:offset,tw,th);
#ifdef _WIN32
        if (kind==0) clear_surroundings(pixels,width*scale);
#endif
        const int parts=api->getParts(doc), part=api->getPart(doc);
        std::string headers;
        if (kind == 1) {
            const std::string query = ".uno:ViewRowColumnHeaders?x="+std::to_string(across)+
                "&y="+std::to_string(down)+"&width=13590&height=9690";
            char* json = api->getCommandValues(doc,query.c_str());
            if (json) {
                if (strlen(json)<32768) headers=json;
                free(json);
            }
        }
        // NUL-separated keys and values. Neither the document nor callbacks choose the field names.
        std::string state=cursor.snapshot();
        auto append = [&](const std::string& key,const std::string& value) {
            state += key; state += '\0'; state += value; state += '\0';
        };
        if (kind==1) {
            if (parts<1 || parts>30) return 25;
            for (int i=0;i<parts;i++) {
                char* name=api->getPartName(doc,i);
                if (!name || strlen(name)>128) { free(name); return 26; }
                append("sheet"+std::to_string(i),name);
                free(name);
            }
        }
        {
            std::lock_guard<std::mutex> guard(cursor.lock);
            printf("tile %d %d %d %d %d %d %ld",ok,tw,th,offset,parts,part,h);
            for (auto box : {cursor.caret,cursor.selection}) printf(" %d %d %d %d",box[0],box[1],box[2],box[3]);
        }
        printf(" %d %zu %zu\n",horizontal,state.size(),headers.size());
        if (!state.empty()) fwrite(state.data(),1,state.size(),stdout);
        if (!headers.empty()) fwrite(headers.data(),1,headers.size(),stdout);
        if (fwrite(pixels.data(),1,pixels.size(),stdout)!=pixels.size() || fflush(stdout)) return 24;
    }
    api->registerCallback(doc,nullptr,nullptr);
    return 0;
}
