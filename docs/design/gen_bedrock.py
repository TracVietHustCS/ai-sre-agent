import sys
from xml.sax.saxutils import quoteattr as q
c=[]
def v(i,label,style,x,y,w,h,p="1"):
    c.append(f'<mxCell id="{i}" value={q(label)} style={q(style)} vertex="1" parent="{p}"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
def e(i,s,t,label="",extra="",p="1",pts=(),pos=0):
    a=''.join(f'<mxPoint x="{x}" y="{y}"/>' for x,y in pts)
    a=f'<Array as="points">{a}</Array>' if a else ''
    st="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;fontSize=11;labelBackgroundColor=#ffffff;strokeColor=#545B64;"+extra
    c.append(f'<mxCell id="{i}" value={q(label)} style={q(st)} edge="1" source="{s}" target="{t}" parent="{p}"><mxGeometry x="{pos}" relative="1" as="geometry">{a}</mxGeometry></mxCell>')
box="rounded=1;whiteSpace=wrap;html=1;fontSize=12;"
grey=box+"fillColor=#F5F5F5;strokeColor=#8C8C8C;fontColor=#232F3E;"
mine=box+"fillColor=#FFE6CC;strokeColor=#D79B00;strokeWidth=2;fontColor=#232F3E;"
cyl="shape=cylinder3;whiteSpace=wrap;html=1;boundedLbl=1;size=10;fontSize=12;fillColor=#F5F5F5;strokeColor=#8C8C8C;fontColor=#232F3E;"
cont="rounded=0;whiteSpace=wrap;html=1;container=1;collapsible=0;verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontStyle=1;fontSize=13;fillColor=none;"
grp="sketch=0;outlineConnect=0;gradientColor=none;html=1;whiteSpace=wrap;fontSize=13;fontStyle=1;container=1;collapsible=0;shape=mxgraph.aws4.group;fillColor=none;verticalAlign=top;align=left;spacingLeft=30;"
ico="sketch=0;outlineConnect=0;fontColor=#232F3E;strokeColor=#ffffff;html=1;fontSize=12;aspect=fixed;"
right="labelPosition=right;verticalLabelPosition=middle;align=left;verticalAlign=middle;spacingLeft=8;"
v("title","Kiến trúc Amazon Bedrock trong AI SRE Agent","text;html=1;fontSize=20;fontStyle=1;align=left;verticalAlign=middle;fontColor=#232F3E;",40,10,700,36)
v("user","Người dùng","shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;fontSize=12;strokeColor=#545B64;fontColor=#232F3E;",55,300,30,60)
v("compose","Docker Compose (chạy local trên máy từng người)",cont+"strokeColor=#2496ED;fontColor=#2496ED;",160,60,620,500)
v("fe","<b>Frontend</b><br>Chat, nút duyệt",grey,30,235,130,70,"compose")
v("be","<b>Agent backend</b><br>FastAPI + LangGraph<br>gồm cả Critic",grey,230,230,160,80,"compose")
v("eval","<b>Eval harness</b><br>30 ca lỗi",grey,230,50,160,60,"compose")
v("llm","<b>LiteLLM</b><br>cheap / strong<br>retry, max_budget $2,5",grey,460,230,130,80,"compose")
v("env","<b>infra/.env</b><br>access key riêng<br>(gitignore)",grey,505,55,105,60,"compose")
v("ml","<b>Model ML</b><br>Classifier, router",grey,30,400,130,70,"compose")
v("pg","PostgreSQL<br>checkpoint",cyl,185,395,105,80,"compose")
v("qd","Qdrant<br>RAG, memory",cyl,330,395,105,80,"compose")
v("kind","Cluster Kubernetes (k3s / kind)",cont+"strokeColor=#326CE5;fontColor=#326CE5;",160,600,460,120)
v("pod","Pod lỗi cần<br>chẩn đoán và sửa","aspect=fixed;sketch=0;html=1;dashed=0;fillColor=#2875E2;strokeColor=#ffffff;fontSize=12;fontColor=#232F3E;shape=mxgraph.kubernetes.icon2;prIcon=pod;"+right,285,36,50,48,"kind")
v("aws","Tài khoản AWS riêng của đồ án",grp+"grIcon=mxgraph.aws4.group_aws_cloud_alt;strokeColor=#232F3E;fontColor=#232F3E;",900,60,780,560)
v("role","<b>IAM user</b> ai-sre-&lt;tên&gt; × 6<br>Chỉ InvokeModel* trên 4 model",ico+"fillColor=#DD344C;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.identity_and_access_management;"+right,150,36,64,64,"aws")
v("tf","<b>Terraform</b> (infra/aws-bedrock)<br>tạo IAM user, policy, Budget",grey+"dashed=1;",540,38,215,56,"aws")
v("region","Gọi từ us-east-1",grp+"grIcon=mxgraph.aws4.group_region;strokeColor=#00A4A6;fontColor=#00A4A6;",30,115,720,300,"aws")
v("brt","<b>Amazon Bedrock</b>","text;html=1;fontSize=12;align=right;verticalAlign=middle;fontColor=#232F3E;",65,118,140,26,"region")
v("br","",ico+"fillColor=#01A88D;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.bedrock;verticalLabelPosition=top;verticalAlign=bottom;",215,116,78,78,"region")
for n,(i,l) in enumerate([("m1","<b>cheap</b>: Nova Micro"),("m2","<b>strong</b>: Claude Haiku 5.5"),("m3","<b>cheap-backup</b>: Nova Lite"),("m4","<b>strong-backup</b>: gpt-oss-120b")]):
    v(i,l,mine+("dashed=1;" if n>1 else ""),450,37+n*62,240,50,"region")
v("bud","<b>AWS Budgets</b> $15/tháng<br>Mail ở 50%, 80%, 100% về 1 email",ico+"fillColor=#7AA116;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.budgets_2;"+right,251,455,66,66,"aws")
v("gem","<b>Gemini</b><br>LLM-as-judge (đề xuất)",grey+"dashed=1;",900,650,200,50)
e("e1","user","fe","","entryX=0;entryY=0.5;")
e("e2","fe","be","",p="compose")
e("e3","be","llm","",p="compose")
e("e4","eval","be","",p="compose")
e("e5","eval","llm","chấm điểm","exitX=1;exitY=0.5;entryX=0.15;entryY=0;",p="compose",pos=-0.55)
e("e6","be","ml","","exitX=0.1;exitY=1;entryX=0.5;entryY=0;",p="compose",pts=((246,335),(95,335)))
e("e7","be","pg","","exitX=0.3;exitY=1;entryX=0.5;entryY=0;",p="compose",pts=((278,365),(237.5,365)))
e("e8","be","qd","","exitX=0.85;exitY=1;entryX=0.5;entryY=0;",p="compose")
e("e9","be","pod","kubeconfig","exitX=0.5;exitY=1;entryX=0.5;entryY=0;",pos=0.56)
e("e10","env","llm","đọc key","exitX=0.5;exitY=1;entryX=0.72;entryY=0;strokeColor=#AAB7B8;",p="compose")
e("e11","llm","br","<b>Gọi model</b> (Converse API)<br>ký bằng access key","exitX=1;exitY=0.5;entryX=0;entryY=0.5;strokeWidth=3;strokeColor=#D79B00;",pos=-0.54)
e("e14","role","br","kiểm tra quyền","exitX=0.5;exitY=1;entryX=0.5;entryY=0;strokeColor=#AAB7B8;",p="aws",pos=0.2)
for n in range(1,5):
    e(f"b{n}","br",f"m{n}","","exitX=1;exitY=0.5;entryX=0;entryY=0.5;"+("dashed=1;" if n>2 else ""),p="region")
e("e12","br","bud","chi phí","exitX=0.5;exitY=1;entryX=0.5;entryY=0;",p="aws")
e("e13","llm","gem","","dashed=1;exitX=0.5;exitY=1;entryX=0;entryY=0.5;")
v("l1","",mine,1160,652,28,18)
v("l1t","Phần Bedrock phụ trách","text;html=1;fontSize=12;align=left;verticalAlign=middle;fontColor=#232F3E;",1196,648,170,26)
v("l2","",box+"fillColor=none;strokeColor=#545B64;dashed=1;",1160,682,28,18)
v("l2t","Dự phòng (LiteLLM tự chuyển), tuỳ chọn, hoặc chạy một lần","text;html=1;fontSize=12;align=left;verticalAlign=middle;fontColor=#232F3E;",1196,678,300,26)
open(sys.argv[1],"w").write('<mxfile><diagram id="bedrock" name="Bedrock"><mxGraphModel adaptiveColors="auto" page="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'+"".join(c)+'</root></mxGraphModel></diagram></mxfile>')
