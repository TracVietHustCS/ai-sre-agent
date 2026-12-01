# AI SRE Agent for Kubernetes

Agent chẩn đoán và sửa lỗi Kubernetes bằng ngôn ngữ tự nhiên, có người duyệt trước khi thay đổi cluster, và kết hợp LLM với các model Machine Learning nhỏ (classifier, router, anomaly detector, RAG) để chính xác hơn và rẻ hơn.

Đồ án môn **Introduction to AI**. Kiến trúc tham khảo từ hai bài của DevOpsCube ([AI Agent Architecture](https://devopscube.com/ai-agent-architecture/), [Build a Kubernetes AI Agent with LangGraph & AWS Bedrock](https://devopscube.com/build-kubernetes-ai-agent/)) và survey [A Survey of AIOps in the Era of Large Language Models](https://doi.org/10.1145/3746635) (ACM Computing Surveys, 2025).

> Trạng thái: đang ở giai đoạn thiết kế và dựng nền. Xem mục [Lộ trình](#11-lộ-trình-và-trạng-thái) để biết phần nào đã xong.

---

## Mục lục

1. [Dự án này là gì](#1-dự-án-này-là-gì)
2. [Demo trong 10 phút](#2-demo-trong-10-phút)
3. [Bức tranh lớn](#3-bức-tranh-lớn)
4. [Luồng một ca lỗi đi qua agent](#4-luồng-một-ca-lỗi-đi-qua-agent)
5. [Các model trong hệ thống](#5-các-model-trong-hệ-thống)
6. [Nguồn dữ liệu](#6-nguồn-dữ-liệu)
7. [Đánh giá (eval harness)](#7-đánh-giá-eval-harness)
8. [Cấu trúc thư mục](#8-cấu-trúc-thư-mục)
9. [Cấu hình](#9-cấu-hình)
10. [Quy ước làm việc](#10-quy-ước-làm-việc)
11. [Lộ trình và trạng thái](#11-lộ-trình-và-trạng-thái)
12. [Thuật ngữ](#12-thuật-ngữ)
13. [Tài liệu tham khảo](#13-tài-liệu-tham-khảo)

---

## 1. Dự án này là gì

**Bài toán.** Khi một pod trong Kubernetes bị lỗi (Pending, CrashLoopBackOff, ImagePullBackOff, OOMKilled…), kỹ sư phải chạy hàng loạt lệnh `kubectl`, đọc events và logs, đoán nguyên nhân, rồi sửa. Agent này làm việc đó thay người: bạn gõ "fix the pod in namespace demo", nó tự điều tra, đề xuất cách sửa, **chờ bạn bấm duyệt**, áp dụng, rồi kiểm tra lại.

**Điểm khác so với bài gốc của DevOpsCube.** Bài gốc là một agent LLM thuần. Dự án này thêm các thành phần AI xung quanh, mỗi thành phần đều có số liệu đo được:

| Thêm gì | Để làm gì | Đo bằng gì |
|---|---|---|
| Issue classifier (ML có giám sát) | Gọi tên loại lỗi ngay từ đầu để agent điều tra đúng hướng | Macro-F1, confusion matrix |
| RAG với vector DB | Agent tra cứu runbook và các ca cũ trước khi đề xuất sửa | Tỉ lệ chẩn đoán đúng có RAG vs không |
| Router ML + LiteLLM (cascade) | Ca dễ dùng model rẻ, ca khó mới dùng model mạnh | Đường đánh đổi chi phí – độ chính xác |
| Anomaly detector (ML không giám sát) | Tự phát hiện bất thường trên metrics và kích hoạt agent | Recall, false positive rate, detection delay |
| Critic model | Model thứ hai review đề xuất sửa trước khi đưa cho người | Số đề xuất sai bị chặn |
| Eval harness + fault injector | Bộ đề 30 ca lỗi có đáp án, chấm tự động | Toàn bộ bảng số liệu của báo cáo |

**Cắt gì so với bài gốc.** Bỏ EKS, Pod Identity, Bedrock-only. Mọi thứ chạy bằng Docker Compose trên laptop hoặc Docker cloud sandbox, cluster mục tiêu là `kind`. Phần hạ tầng được giữ ở mức tối thiểu để đồ án đúng theme AI.

---

## 2. Demo trong 10 phút

> Mục này chỉ có lệnh. Lý thuyết ở mục 3 trở đi.

**Yêu cầu máy:** Docker, `kind`, `kubectl`, Python 3.11+, và một API key LLM (Gemini free tier là đủ để chạy thử).

```bash
git clone https://github.com/TracVietHustCS/ai-sre-agent.git
cd ai-sre-agent
cp .env.example .env            # điền GEMINI_API_KEY hoặc key khác

make kind                       # tạo cluster kind + metrics-server
make up                         # docker compose up: backend, frontend, litellm, postgres, qdrant
make inject SCENARIO=02-pending # tạo một pod lỗi (nodeSelector không khớp node nào)
```

Mở http://localhost:3000, gõ:

```
fix the pending pod in namespace demo
```

Agent sẽ điều tra, hiện đề xuất sửa và nút **Apply this fix**. Bấm duyệt, chờ vài giây, kiểm tra:

```bash
kubectl get pod -n demo          # pod đã Running
make down                        # dọn dẹp
```

Chạy bộ đánh giá đầy đủ (mất khoảng 30–60 phút, tốn token):

```bash
make eval MODEL=cheap            # hoặc MODEL=strong
```

Kết quả nằm ở `results/<timestamp>/summary.md`.

---

## 3. Bức tranh lớn

### 3.1 Kiến trúc

```mermaid
flowchart TB
    User([Người dùng])
    Providers[(LLM providers<br/>Gemini / Bedrock / OpenAI)]

    subgraph Compose["Docker Compose — phần 'bác sĩ'"]
        direction TB
        subgraph Core["Lõi agent"]
            FE[Frontend<br/>Next.js hoặc Streamlit]
            BE[Agent backend<br/>FastAPI + LangChain + LangGraph]
            LL[LiteLLM<br/>LLM gateway, budget, fallback]
            PG[(PostgreSQL<br/>checkpoints, lịch sử)]
        end
        subgraph ML["Model AI phụ trợ"]
            CLF[Issue classifier<br/>scikit-learn]
            RT[Router<br/>scikit-learn]
            EMB[Embedding<br/>sentence-transformers]
            QD[(Qdrant<br/>vector DB, RAG + memory)]
            AD[Anomaly detector<br/>Isolation Forest]
        end
        subgraph Tooling["Đo lường"]
            INJ[Fault injector]
            EVAL[Eval harness]
            LF[Langfuse<br/>tuỳ chọn]
        end
    end

    subgraph Kind["kind cluster — phần 'bệnh nhân'"]
        PODS[Demo pods bị lỗi]
        MS[metrics-server]
    end

    User --> FE --> BE
    BE --> LL --> Providers
    BE --> PG
    BE -->|tool| CLF
    BE -->|node route| RT
    BE --> EMB --> QD
    AD -->|tự kích hoạt| BE
    MS --> AD
    BE -->|kubeconfig| PODS
    INJ --> PODS
    EVAL --> BE
    BE -.-> LF
```

### 3.2 Khối nào, ở đâu, làm gì

| Khối | Chạy ở | Vai trò | Công nghệ |
|---|---|---|---|
| Frontend | compose | Chat UI, nút Approve / Discard, hiển thị token và chi phí | Next.js (từ repo gốc) hoặc Streamlit (bản tối giản) |
| Agent backend | compose | Bộ não điều phối: state machine, tool, approval gate, guardrails | FastAPI, LangChain, LangGraph |
| LiteLLM | compose | Một API duy nhất cho mọi nhà cung cấp LLM; đổi model bằng config; fallback; đếm tiền; chặn vượt ngân sách | LiteLLM proxy |
| PostgreSQL | compose | Lưu checkpoint của LangGraph để dừng chờ duyệt rồi chạy tiếp; lịch sử phiên | PostgresSaver |
| Issue classifier | compose (trong backend hoặc service riêng) | Text events/describe → nhãn loại lỗi + độ tin cậy | TF-IDF + Logistic Regression |
| Router | trong backend | Quyết định ca này dùng model rẻ hay mạnh | Logistic Regression / Gradient Boosting |
| Embedding | compose | Text → vector 384 chiều | `all-MiniLM-L6-v2`, chạy CPU |
| Qdrant | compose | Lưu vector của runbook, docs, ca đã xử lý; tìm theo nghĩa | Qdrant |
| Anomaly detector | compose, chạy nền | Nhìn metrics, kêu khi bất thường, gọi agent | Isolation Forest |
| Fault injector | script | Tạo lỗi có nhãn trong kind, chụp text, dọn dẹp | Python + YAML |
| Eval harness | script / container | Chạy agent qua toàn bộ ca, chấm, xuất bảng | Python |
| Langfuse | compose, tuỳ chọn | Trace từng LLM call và tool call | Langfuse self-host |
| kind cluster | Docker | Cluster mục tiêu, nơi tạo lỗi và sửa | kind + metrics-server |
| LLM providers | ngoài | Model `cheap` (Gemini Flash / Groq) và `strong` (Claude / GPT / Bedrock) | qua LiteLLM |

### 3.3 Ba ý tưởng cốt lõi

1. **LLM là bộ não, tool là tay chân.** LLM không tự chạy lệnh. Nó trả về "tôi muốn gọi tool X với tham số Y"; code của backend chạy tool rồi đưa kết quả lại cho LLM. Mỗi tool là một hàm Python có `@tool` và docstring; docstring là thứ duy nhất LLM đọc để biết tool làm gì.
2. **Model nhỏ làm việc rẻ và nhanh để LLM đỡ việc.** Classifier gọi tên lỗi trong vài mili giây. Anomaly detector chạy liên tục mà không tốn token. Router tránh gọi model đắt khi không cần. Đây là hướng mà survey ACM 2025 (mục 7.1, 7.4) gọi là tích hợp LLM với model nhỏ.
3. **Mọi thứ phải đo được.** Mỗi thành phần thêm vào đều chạy qua eval harness và cho ra một dòng trong bảng kết quả. Không có số liệu thì không merge.

---

## 4. Luồng một ca lỗi đi qua agent

```mermaid
flowchart LR
    R[Route<br/>classifier + router ML<br/>code thuần] --> D[Diagnose<br/>ReAct loop với read tools<br/>model theo router]
    D --> S[Select issue<br/>nếu phát hiện nhiều lỗi]
    S --> P[Propose fix<br/>RAG từ Qdrant<br/>luôn model strong]
    P --> C[Critic<br/>model thứ hai review]
    C -->|bác bỏ| P
    C -->|chấp nhận| A{Approval<br/>người duyệt}
    A -->|Discard| END1([Kết thúc])
    A -->|Approve| AP[Apply<br/>write tools qua guards.py<br/>luôn model strong]
    AP --> V[Verify<br/>đọc lại cluster<br/>model theo router]
    V -->|đạt| END2([Goal achieved])
    V -->|chưa đạt, < 3 lần| P
```

Chi tiết từng bước:

| Bước | Ai làm | Việc gì | Có sẵn trong repo gốc? |
|---|---|---|---|
| **Route** | code thuần, không LLM | Lấy events của namespace, gọi classifier → nhãn + confidence; tính đặc trưng; router trả `cheap` hoặc `strong`; ghi vào state | Mới |
| **Diagnose** | LLM (tier theo router) | Vòng lặp ReAct: nghĩ → gọi read tool → xem kết quả → lặp, đến khi đủ thông tin viết báo cáo chẩn đoán | Có |
| **Select issue** | LLM hoặc người | Nếu tìm thấy nhiều lỗi, chọn lỗi để xử lý | Có |
| **Propose fix** | LLM `strong` | Tra Qdrant lấy runbook và ca cũ tương tự, đề xuất một cách sửa cụ thể kèm tool call sẽ dùng | Có, thêm RAG |
| **Critic** | LLM (prompt reviewer) | Đọc chẩn đoán, bằng chứng, cách sửa; trả về chấp nhận hay bác bỏ kèm lý do | Mới |
| **Approval** | người | LangGraph lưu checkpoint vào PostgreSQL và dừng. Người bấm Approve, Discard, hoặc gõ hướng dẫn khác | Có |
| **Apply** | LLM `strong` + guards | Gọi write tool; `guards.py` chặn các thao tác cấm (sửa RBAC của chính agent, đụng workload hệ thống) | Có |
| **Verify** | LLM (tier theo router) | Đọc lại trạng thái, kết luận đã sửa chưa. Chưa thì quay lại Propose fix, tối đa 3 lần, lần retry leo thang lên `strong` | Có, thêm leo thang |

**Agent loop và state machine.** Toàn bộ quy trình trên là một **state machine** do LangGraph định nghĩa (`agent/graph.py`): bước nào chạy sau bước nào là cố định. Bên trong các bước Diagnose, Propose, Apply, Verify là **agent loop** kiểu ReAct: LLM tự quyết định gọi tool nào, bao nhiêu lần. Hai cơ chế kết hợp: quy trình cứng để an toàn, vòng lặp mềm để linh hoạt.

**Memory.** Có hai loại. *Ngắn hạn:* messages và state của phiên hiện tại, lưu checkpoint trong PostgreSQL để dừng chờ duyệt rồi tiếp tục mà không điều tra lại. *Dài hạn:* ca đã sửa xong được embedding và lưu vào Qdrant, lần sau gặp ca tương tự agent tìm lại được.

---

## 5. Các model trong hệ thống

### 5.1 Bảng tổng hợp

| Model | Loại học | Vào → Ra | Thuật toán / nguồn | Dữ liệu train | Đo bằng | Gắn vào đâu |
|---|---|---|---|---|---|---|
| Issue classifier | Supervised, 12–15 lớp | Text events + describe → nhãn + confidence | TF-IDF (unigram + bigram) + Logistic Regression; bản 2: embedding + logistic | 200–500 mẫu tự sinh từ fault injector | Macro-F1, precision/recall từng lớp, confusion matrix | Tool `classify_issue`, gọi trong node Route |
| Router | Supervised, 2 lớp | Đặc trưng ca lỗi → xác suất "model rẻ giải được" | Logistic Regression hoặc HistGradientBoosting | 100–200 dòng từ eval chạy bằng model rẻ | Precision lớp "giải được"; đường chi phí – độ chính xác end-to-end | Node Route, ghi `model_tier` vào state |
| Anomaly detector | Unsupervised | 23 metrics/phút của một pod → điểm bất thường | Isolation Forest; bản 2: autoencoder nhỏ | Metrics lúc cluster khoẻ (OpenNetAI Sock Shop) | Recall trên cửa sổ chaos, false positive rate, detection delay | Service nền `detector`, gọi `/api/query` khi vượt ngưỡng |
| Embedding | Representation, dùng sẵn | Text → vector 384 chiều | `sentence-transformers/all-MiniLM-L6-v2` (hoặc Bedrock Titan) | Không train | Gián tiếp qua RAG | Nạp runbook vào Qdrant; truy vấn trong Propose fix |
| Log clusterer (tuỳ chọn) | Unsupervised, không train | Các dòng events/logs → cụm + dòng đại diện | Embedding + HDBSCAN / k-means | Không train | Token giảm bao nhiêu, độ chính xác giữ nguyên không | Tool đọc logs trả bản đã gom |
| LLM `cheap` | Generative, API | Hội thoại + kết quả tool → hành động tiếp | Gemini Flash / Groq qua LiteLLM | Không | Qua eval | Diagnose, Verify khi router chọn |
| LLM `strong` | Generative, API | như trên | Claude / GPT / Bedrock qua LiteLLM | Không | Qua eval | Propose fix, Apply, Critic, và khi router chọn |
| LLM-as-judge | Generative, API | Chẩn đoán + đáp án → 0/1 | Model khác với model bị chấm | Không | — | Trong eval harness |

### 5.2 Issue classifier

**Làm gì.** Nhận text từ `kubectl describe pod` và events, trả về loại lỗi. Giống bộ lọc spam: đọc text, gán nhãn.

**Dữ liệu trông thế nào.** Mỗi mẫu là một cặp (text, nhãn):

```
X: Warning  FailedScheduling  3m  default-scheduler  0/1 nodes are available:
   1 node(s) didn't match Pod's node affinity/selector, 1 Insufficient memory.
y: SCHEDULING_CONSTRAINT
```
```
X: Warning  Failed   2m  kubelet  Failed to pull image "nginx:1.27.notreal": tag not found
   Warning  BackOff  30s kubelet  Back-off pulling image "nginx:1.27.notreal"
y: IMAGE_NOT_FOUND
```
```
X: Last State: Terminated  Reason: OOMKilled  Exit Code: 137  Restart Count: 3
   Warning  BackOff  1m  kubelet  Back-off restarting failed container
y: OOM_KILLED
```

**Cơ chế.** Bước 1, TF-IDF đổi text thành vector: mỗi từ (và cặp từ liền nhau) là một cột; điểm cao cho từ xuất hiện nhiều trong mẫu này nhưng hiếm trên toàn bộ dữ liệu (`oomkilled`, `137` điểm cao; `kubelet` gần 0). Bước 2, Logistic Regression giữ một bộ trọng số cho mỗi nhãn, tính điểm = tổng (giá trị cột × trọng số), đưa qua softmax thành xác suất. Nhãn có xác suất cao nhất là câu trả lời, xác suất đó là confidence.

**Train.** `scripts/train_classifier.py`, scikit-learn, vài giây trên CPU, xuất `models/classifier.pkl`.

**Gắn vào agent.** `tools/classify.py` nạp file `.pkl`, bọc bằng `@tool`, thêm vào `diag_tools`. Hàm làm sạch text (xoá tên pod, hash, IP, timestamp) phải giống hệt lúc train.

### 5.3 Router

**Làm gì.** Trước khi chạy agent, dự đoán ca này model rẻ có giải được không. Nếu có, dùng `cheap` cho Diagnose và Verify; nếu không, dùng `strong`.

**Dữ liệu.** Tự sinh từ eval: chạy toàn bộ ca bằng model rẻ, mỗi ca một dòng:

```
classifier_label | confidence | n_events | n_warning | n_resources | cheap_solved
IMAGE_NOT_FOUND  | 0.96       | 6        | 3         | 2           | 1
NETWORK_POLICY   | 0.55       | 14       | 2         | 6           | 0
```

**Cơ chế.** Logistic Regression trên 7–10 đặc trưng số, trả xác suất. Ngưỡng (`ROUTER_THRESHOLD`) là nút chỉnh: cao thì an toàn nhưng tốn, thấp thì rẻ nhưng sai nhiều. Chạy eval với nhiều ngưỡng để vẽ đường đánh đổi.

**Phân biệt với LiteLLM.** Router trả lời "ca này khó hay dễ" dựa trên nội dung. LiteLLM trả lời "gọi model đó thì gọi đi đâu, key nào, lỗi thì fallback đâu, tốn bao nhiêu" dựa trên trạng thái kỹ thuật. LiteLLM không đọc nội dung ca lỗi.

### 5.4 Anomaly detector

**Làm gì.** Nhìn metrics của pod theo thời gian và kêu khi thấy lạ, để tự kích hoạt agent mà không cần người gõ lệnh.

**Dữ liệu.** OpenNetAI Sock-Shop-Dataset: file `train/metric-pod-*.csv` có 24 cột (CPU, memory RSS, working set, network bytes…), một dòng mỗi phút, 4 ngày bình thường. Thư mục `test/` là 2 ngày có chaos, file `container-chaos-info.csv` ghi 94 lần inject (cpu-stress, memory-stress, network-delay) kèm timestamp và target.

**Cơ chế.** Isolation Forest: dựng 100 cây cắt ngẫu nhiên; điểm bình thường nằm trong đám đông nên cần nhiều nhát cắt mới bị cô lập, điểm bất thường cần ít nhát. Train chỉ trên dữ liệu bình thường (không nhãn); file chaos-info chỉ dùng để chấm.

**Tiền xử lý.** Cột `_total` là counter cộng dồn, phải đổi thành tốc độ (hiệu hai dòng liên tiếp, như `rate()` của Prometheus). Chuẩn hoá mỗi cột về cùng thang vì memory tính bằng trăm triệu còn CPU là 0,00x.

### 5.5 Embedding và RAG

**Làm gì.** Biến text thành vector sao cho nghĩa giống nhau thì vector gần nhau. "Pod không kéo được image" và "ImagePullBackOff" ra hai vector sát nhau dù không chung từ.

**RAG (Retrieval-Augmented Generation).** Trước khi đề xuất sửa, agent lấy text chẩn đoán → embedding → tìm trong Qdrant 3–5 đoạn runbook hoặc ca cũ gần nhất → nhét vào prompt. LLM trả lời dựa trên tài liệu thật thay vì chỉ trí nhớ.

**Nạp dữ liệu.** `scripts/ingest_runbooks.py`: chunk các file Markdown runbook và docs Kubernetes thành đoạn 300–500 token, embedding, lưu kèm metadata (nguồn, nhãn lỗi, resource kind).

### 5.6 Critic

Một lượt gọi LLM với prompt "bạn là reviewer SRE": đọc chẩn đoán, bằng chứng và cách sửa đề xuất; trả JSON `{accept: bool, reason: str}`. Bác bỏ thì quay lại Propose fix kèm lý do. Đo bằng số đề xuất sai bị chặn trên các ca "gài bẫy" (triệu chứng giống nhau, nguyên nhân khác nhau).

---

## 6. Nguồn dữ liệu

Không có dataset công khai nào chứa sẵn events/describe Kubernetes kèm nhãn nguyên nhân gốc. Vì vậy phần lớn dữ liệu được **tự sinh có kiểm soát** trên kind bằng fault injector (cách làm chuẩn trong chaos engineering, nhãn chính xác 100%). Các nguồn ngoài dùng để lấy kịch bản, runbook và metrics.

### 6.1 Bảng nguồn

| Nguồn | Dùng cho | Có gì | Giấy phép | Cách lấy |
|---|---|---|---|---|
| [Saif-hadd/Kubernetes-Troubleshooting-Lab](https://github.com/Saif-hadd/Kubernetes-Troubleshooting-Lab) | Kịch bản lỗi, RAG | 15 scenario, mỗi cái có manifest lỗi + README theo khuôn Symptoms → Root cause → Diagnosis → Resolution → Prevention, có output mẫu của `kubectl describe` | MIT | Clone; dùng 11 scenario chạy được trên kind (bỏ 06, 13, 14, 15 là lỗi cấp cluster) |
| [Goren17/k8s-troubleshooting-lab](https://github.com/Goren17/k8s-troubleshooting-lab) | Kịch bản lỗi | 7 scenario có `broken/` và `fixed/`, script `apply-scenario.sh`, `check-scenario.sh`, `reset-lab.sh` | Chưa thấy license | Tham khảo cấu trúc và script, dẫn nguồn, không copy nguyên |
| [vamsidulla/kubernetes-troubleshooting-labs](https://github.com/vamsidulla/kubernetes-troubleshooting-labs) | RAG | 6 lab broken/fixed + 30 file runbook Markdown cho AKS (RBAC, DNS, PVC, probe, egress…) | MIT | Clone, nạp runbook vào Qdrant |
| [OpenNetAI/Sock-Shop-Dataset](https://github.com/OpenNetAI/Sock-Shop-Dataset) | Anomaly detector | 7 ngày metrics pod và node của Sock Shop trên Kubernetes: 4 ngày bình thường, 2 ngày container chaos, 1 ngày node chaos; `container-chaos-info.csv` là đáp án | MIT | Clone, ~128 MB nằm trong repo |
| [Kubernetes docs: Debug Pods](https://kubernetes.io/docs/tasks/debug/debug-application/debug-running-pod/), [Debug Services](https://kubernetes.io/docs/tasks/debug/debug-application/debug-service/) | RAG | Hướng dẫn chẩn đoán chính thức | CC BY 4.0 | Tải, chunk, nạp Qdrant, giữ attribution |
| Kịch bản tự viết | Kịch bản lỗi | ~10 ca bổ sung: RBAC forbidden, NetworkPolicy chặn, PVC Pending, taint/toleration, probe sai path… | Của dự án | `scenarios/` |
| Dữ liệu tự sinh | Classifier, eval | Text events/describe có nhãn, sinh bằng injector, tham số hoá tên/namespace/image để nhân mẫu | Của dự án | `make generate-data` → `data/samples.jsonl` |
| Dữ liệu từ eval | Router | Đặc trưng ca lỗi + kết quả model rẻ đúng/sai | Của dự án | `make eval MODEL=cheap` → `results/` |

### 6.2 Luồng dữ liệu

```mermaid
flowchart LR
    LABS[3 repo lab + ca tự viết] --> SC[scenarios/<br/>break.yaml + expected.yaml]
    SC -->|fault injector trên kind| SAMPLES[data/samples.jsonl<br/>text + nhãn]
    SAMPLES --> CLF[Issue classifier]
    SC -->|eval harness| RES[results/*.csv]
    RES --> RT[Router]
    RB[Runbook + docs Kubernetes] -->|embedding| QD[(Qdrant)]
    QD --> RAG[RAG trong Propose fix]
    ONA[OpenNetAI metrics] --> AD[Anomaly detector]
```

### 6.3 Bộ nhãn chuẩn

Dùng nguyên nhân gốc làm nhãn, không dùng trạng thái (CrashLoopBackOff là triệu chứng, có nhiều nguyên nhân):

```
IMAGE_NOT_FOUND          IMAGE_PULL_AUTH          BAD_COMMAND_OR_ARGS
MISSING_CONFIG           MISSING_SECRET           PROBE_FAILURE
OOM_KILLED               CPU_OR_MEMORY_PRESSURE   SCHEDULING_CONSTRAINT
VOLUME_MOUNT_OR_PVC      SERVICE_SELECTOR_OR_PORT DNS_FAILURE
NETWORK_POLICY           RBAC_FORBIDDEN           APP_DEPENDENCY_FAILURE
```

### 6.4 Quy ước dữ liệu

- Tách train/test **theo biến thể kịch bản** (train: biến thể 1–4, test: biến thể 5), không trộn ngẫu nhiên từng dòng.
- Xoá tên pod, replica-set hash, IP, timestamp, container ID khỏi text trước khi train và trước khi predict (cùng một hàm `_normalize`).
- Tên file kịch bản (`oom_failure.yaml`) không được lọt vào input của model hay agent.
- Giữ một tập test "chưa từng thấy": một loại lỗi trên app chưa xuất hiện trong train.
- Mọi nguồn ngoài ghi link, license, ngày tải trong `docs/DATA_SOURCES.md`.

### 6.5 Đã xem nhưng không dùng

Để người sau khỏi tìm lại: **RCAEval** và bộ **telemetry Zenodo (Online Boutique / Sock Shop / Train Ticket)** hợp cho root-cause ở mức service trên metrics và traces, chưa cần ở phạm vi này; **Loghub** không phải Kubernetes; **ITBench, AIOpsLab, AIOpsArena, coroot/rca-lab** là framework nặng (AIOpsArena cần 32 core / 64 GB); **Kaggle K8s anomaly** không xác minh được schema; **ilyasstrh/k8s-failure-dataset-generator** cột nhãn trống.

---

## 7. Đánh giá (eval harness)

**Eval harness** là script bao quanh agent để chạy tự động bộ đề 30 ca lỗi, chấm điểm và xuất bảng. Đây là nguồn của mọi số liệu trong báo cáo.

### 7.1 Bộ đề

Mỗi ca là một thư mục:

```
scenarios/07-missing-configmap/
├── break.yaml       # manifest tạo lỗi
├── fix.yaml         # một cách sửa đúng (đáp án tham khảo)
├── expected.yaml    # nhãn, nguyên nhân, cách sửa chấp nhận được, độ khó
└── cleanup.sh
```

```yaml
# expected.yaml
category: MISSING_CONFIG
root_cause_keywords: [configmap, not found, app-config]
acceptable_fixes: [create_configmap, patch_deployment_remove_volume]
difficulty: easy
```

### 7.2 Vòng lặp

```
với mỗi ca:
  apply break.yaml → chờ lỗi "chín" (30–60 s)
  gọi /api/query "fix the broken pod in namespace demo"
  ghi lại: chẩn đoán, đề xuất, số tool call, token, chi phí, thời gian
  tự động Approve
  kiểm tra pod Running? đề xuất nằm trong acceptable_fixes?
  LLM-as-judge: chẩn đoán có cùng nguyên nhân với đáp án không? (0/1)
  cleanup → ca tiếp
```

### 7.3 Thước đo

| Nhóm (theo survey ACM 2025, mục 6.1) | Metric của dự án |
|---|---|
| Classification task metrics | Macro-F1, precision/recall của classifier và anomaly detector |
| Generation task metrics | Diagnosis accuracy (LLM-as-judge), chất lượng báo cáo |
| Execution task metrics | Fix success rate, số tool call, token, chi phí mỗi ca, thời gian |
| Manual evaluation | Chấm tay theo thang 5 mức: Precise / Imprecise / Hallucination / Reasoning error / Retrieval error |

### 7.4 Bảng kết quả mong muốn

Mỗi cấu hình một dòng, mỗi dòng chạy 3 lần lấy trung bình:

| Cấu hình | Chẩn đoán đúng | Sửa thành công | Tool calls TB | Chi phí/ca |
|---|---|---|---|---|
| Chỉ `cheap` (baseline rẻ) | | | | |
| Chỉ `strong` (baseline mạnh) | | | | |
| + classifier | | | | |
| + RAG | | | | |
| + router (cascade), các ngưỡng 0.5 / 0.7 / 0.8 / 0.9 | | | | |
| + critic | | | | |

Kiểu bảng này gọi là **ablation**: bỏ hoặc thêm từng thành phần để thấy nó đóng góp bao nhiêu.

---

## 8. Cấu trúc thư mục

```
ai-sre-agent/
├── README.md
├── docker-compose.yml
├── Makefile                      # kind, up, down, inject, generate-data, eval
├── .env.example
├── agent-backend/
│   └── app/
│       ├── main.py               # FastAPI: /api/query, /api/decision, /healthz, /metrics
│       ├── agent/
│       │   ├── graph.py          # StateGraph: thứ tự các node, retry, interrupt
│       │   ├── state.py          # AgentState: messages, issues, model_tier, ...
│       │   ├── nodes.py          # logic từng node: route, diagnose, propose, critic, apply, verify
│       │   └── parsing.py        # trích JSON/field từ câu trả lời LLM
│       ├── tools/
│       │   ├── kube.py           # kết nối cluster (in-cluster hoặc kubeconfig)
│       │   ├── read.py           # read tools
│       │   ├── write.py          # write tools
│       │   ├── guards.py         # guardrails cho write
│       │   ├── classify.py       # tool classify_issue (nạp classifier.pkl)
│       │   └── retrieve.py       # tool tra Qdrant
│       └── infra/
│           ├── llm.py            # ChatOpenAI → LiteLLM, get_model(tier)
│           ├── checkpointer.py   # PostgresSaver / InMemorySaver
│           ├── router.py         # nạp router.pkl, tính đặc trưng
│           └── usage_tracker.py  # token, chi phí
├── agent-interface/              # UI (Next.js từ repo gốc hoặc Streamlit)
├── litellm/
│   └── config.yaml               # model_list: cheap, strong; fallbacks; budget
├── models/                       # classifier.pkl, router.pkl, anomaly.pkl (git-lfs hoặc tải)
├── scripts/
│   ├── train_classifier.py
│   ├── train_router.py
│   ├── train_anomaly.py
│   └── ingest_runbooks.py
├── scenarios/                    # 30 ca lỗi: break.yaml, fix.yaml, expected.yaml
├── injector/                     # fault injector: tạo lỗi, chụp text, dọn dẹp
├── eval/                         # eval harness, LLM-as-judge, tổng hợp bảng
├── detector/                     # anomaly detector chạy nền
├── data/                         # samples.jsonl, runbooks/, external/ (gitignore phần lớn)
├── results/                      # output eval theo timestamp
└── docs/
    ├── DATA_SOURCES.md
    ├── models.md
    └── evaluation.md
```

---

## 9. Cấu hình

| Biến | Mặc định | Ý nghĩa | Hay chỉnh? |
|---|---|---|---|
| `LITELLM_URL` | `http://litellm:4000/v1` | Địa chỉ gateway | Ít |
| `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `AWS_*` | | Key của nhà cung cấp, LiteLLM đọc | Có |
| `LITELLM_MAX_BUDGET` | `20` | USD, vượt là chặn | Có |
| `ROUTER_THRESHOLD` | `0.8` | Xác suất tối thiểu để dùng `cheap`; `0` = ép toàn bộ `cheap`, `1` = ép toàn bộ `strong` | Có, khi chạy eval |
| `REQUIRE_APPROVAL` | `true` | Dừng chờ người duyệt; eval harness đặt `false` kèm auto-approve | Chỉ trong eval |
| `MAX_REMEDIATION_ATTEMPTS` | `3` | Số lần retry Verify → Propose | Ít |
| `CLASSIFIER_PATH`, `ROUTER_PATH` | `/app/models/*.pkl` | Đường dẫn model | Ít |
| `QDRANT_URL` | `http://qdrant:6333` | Vector DB | Ít |
| `DATABASE_URL` | `postgresql://…` | Để trống thì dùng InMemorySaver | Ít |
| `KUBECONFIG` | `/root/.kube/config` | Mount từ máy chủ; kind trỏ `127.0.0.1` nên backend cần `network_mode: host` hoặc sửa địa chỉ API server | Khi setup |

---

## 10. Quy ước làm việc

- **Mỗi thay đổi phải qua eval** (`make eval MODEL=cheap`) trước khi merge; kết quả đính kèm PR.
- **Phát triển bằng model rẻ, lấy số cuối bằng model mạnh.** Chạy 30 ca × nhiều cấu hình × 3 lần tốn tiền; free tier là để chạy nháp.
- **Mỗi giai đoạn chỉ thay một thứ** rồi đo lại, để biết chính xác cái gì gây ra thay đổi.
- **Không commit `.env`, key, token.** Nếu lỡ đẩy lên thì xoay key ngay.
- **Vibe code có kiểm soát:** ghim phiên bản `langchain`, `langgraph`, `scikit-learn` trong `requirements.txt`; phiên bản scikit-learn lúc train và lúc chạy phải trùng (file `.pkl` không tương thích chéo); kiểm tra API LangGraph theo đúng phiên bản đã cài.
- **Tool mới = hàm Python + `@tool` + docstring rõ ràng.** Docstring là mô tả LLM đọc; viết cho LLM, không viết cho người.
- **Write tool luôn đi qua `guards.py`**, kể cả khi người đã duyệt.

---

## 11. Lộ trình và trạng thái

- [ ] **Giai đoạn 0 — Nền.** Agent tối giản chạy bằng compose + kind + LiteLLM, chữa được ca nodeSelector. (Vibe code, lấy repo DevOpsCube làm tham chiếu.)
- [ ] **Giai đoạn 1 — Dữ liệu và thước đo.** 30 kịch bản có nhãn, fault injector, eval harness, baseline `cheap` và `strong`.
- [ ] **Giai đoạn 2 — Classifier.** Train, đo, bọc thành tool, eval lại.
- [ ] **Giai đoạn 3 — RAG và memory.** Embedding, Qdrant, nạp runbook, Propose fix dùng RAG, lưu ca đã xử lý.
- [ ] **Giai đoạn 4 — Router và cascade.** Train router từ eval, node Route, leo thang khi retry, đường chi phí – độ chính xác.
- [ ] **Giai đoạn 5 — Tuỳ chọn.** Critic, anomaly detector tự kích hoạt, log clusterer, Langfuse, sơ đồ Mermaid tài nguyên.
- [ ] **Giai đoạn 6 — Báo cáo và demo.** Viết theo khung data → tasks → methods → evaluation; chấm tay 30 ca theo thang 5 mức; demo live một ca.

Nguyên tắc: dừng ở bất kỳ giai đoạn nào vẫn có một đồ án hoàn chỉnh kèm số liệu.

---

## 12. Thuật ngữ

| Term | Nghĩa trong dự án |
|---|---|
| **Agent** | Ứng dụng dùng LLM để hiểu mục tiêu, tự chọn hành động tiếp theo và gọi tool để làm. Agent = runtime + LLM + tools + memory + instructions. |
| **Tool** | Hàm Python mà LLM có thể yêu cầu chạy. LLM chỉ ra lệnh, code chạy. |
| **Tool calling / TAG** | Cơ chế LLM trả về tên tool + tham số thay vì chữ. Survey gọi là Tool-Augmented Generation. |
| **ReAct loop** | Vòng lặp nghĩ → gọi tool → xem kết quả → nghĩ tiếp, đến khi xong. |
| **State machine** | Quy trình có các bước và chuyển bước cố định. LangGraph `StateGraph`. |
| **Checkpoint** | Ảnh chụp toàn bộ state của agent tại một thời điểm, để dừng rồi tiếp tục. |
| **Approval gate** | Điểm dừng bắt buộc chờ người duyệt trước khi ghi vào cluster. |
| **Guardrail** | Luật cứng chặn hành động nguy hiểm, không phụ thuộc LLM. |
| **Supervised learning** | Học từ ví dụ có đáp án (nhãn). Classifier, router. |
| **Unsupervised learning** | Học không cần nhãn, tự tìm cấu trúc. Anomaly detector, clusterer. |
| **Feature / đặc trưng** | Con số mô tả một mẫu mà model nhìn vào. |
| **TF-IDF** | Cách đổi text thành số: từ xuất hiện nhiều trong mẫu nhưng hiếm toàn cục được điểm cao. |
| **Logistic Regression** | Thuật toán phân loại tuyến tính, trả xác suất. Dù tên có "regression". |
| **Isolation Forest** | Thuật toán phát hiện bất thường: điểm dễ bị cô lập bằng cắt ngẫu nhiên là điểm lạ. |
| **Embedding** | Vector số đại diện cho nghĩa của text; nghĩa gần thì vector gần. |
| **RAG** | Retrieval-Augmented Generation: tìm tài liệu liên quan rồi nhét vào prompt. |
| **Vector DB** | Cơ sở dữ liệu lưu vector và tìm theo khoảng cách. Qdrant. |
| **Cascade / router** | Thử model rẻ trước, chỉ leo lên model đắt khi cần. |
| **LiteLLM** | Gateway một API cho mọi nhà cung cấp LLM; không biết ca nào khó, chỉ chuyển cuộc gọi. |
| **Eval harness** | Code bao quanh agent để chạy bộ đề tự động và chấm điểm. |
| **Ground truth** | Đáp án đúng do người tạo, dùng để đối chiếu. |
| **Baseline** | Mốc so sánh: kết quả của phiên bản đơn giản nhất. |
| **Ablation** | Thêm/bỏ từng thành phần để đo đóng góp. |
| **Macro-F1** | Trung bình F1 của mọi lớp, mỗi lớp nặng như nhau. |
| **Confusion matrix** | Bảng nhãn thật × nhãn đoán, cho thấy model nhầm cặp nào. |
| **Data leakage** | Đáp án lọt vào input hoặc test trùng train, làm điểm cao giả. |
| **LLM-as-judge** | Dùng một LLM khác chấm đầu ra khó so khớp bằng chuỗi. |
| **Fault injection / chaos engineering** | Cố tình tạo lỗi có kiểm soát để kiểm tra hệ thống và sinh dữ liệu có nhãn. |

---

## 13. Tài liệu tham khảo

**Kiến trúc tham khảo**
- Bibin Wilson. *AI Agent Architecture: Runtimes, Memory, Tools & Guardrails Explained.* DevOpsCube, 2026. https://devopscube.com/ai-agent-architecture/
- Bibin Wilson, Aswin Vijayan. *How to Build a Kubernetes AI Agent with LangGraph & AWS Bedrock.* DevOpsCube, 2026. https://devopscube.com/build-kubernetes-ai-agent/ — code: https://github.com/techiescamp/kubernetes-ai-projects

**Học thuật**
- Zhang, L., Jia, T., Jia, M., et al. *A Survey of AIOps in the Era of Large Language Models.* ACM Computing Surveys 58(2), Article 44, 2025. https://doi.org/10.1145/3746635 — khung phân loại tasks, methods, evaluation; các hướng mở 7.1, 7.2, 7.4 mà dự án hướng tới.
- Han, Y., et al. *The potential of one-shot failure root cause analysis: Collaboration of the large language model and small classifier.* ASE 2024. — tiền lệ cho classifier + LLM.
- Chen, Y., Shetty, M., et al. *AIOpsLab: A holistic framework to evaluate AI agents for enabling autonomous clouds.* 2025. — fault injection để đánh giá agent.
- Wang, Z., et al. *RCAgent: Cloud root cause analysis by autonomous agents with tool-augmented large language models.* CIKM 2024.
- Zhang, D., et al. *LM-PACE: Confidence estimation by large language models for effective root causing of cloud incidents.* FSE 2024 Companion. — confidence và calibration.
- Roy, D., et al. *Exploring LLM-based agents for root cause analysis.* FSE 2024 Companion. — thang chấm định tính 5 mức.
- Namrud, Z., et al. *KubePlaybook: A repository of Ansible playbooks for Kubernetes auto-remediation with LLMs.* ICPE 2024 Companion.
- Malul, E., et al. *GenKubeSec: LLM-based Kubernetes misconfiguration detection, localization, reasoning, and remediation.* 2024.

**Công cụ**
- LangChain, LangGraph: https://github.com/langchain-ai/langchain, https://github.com/langchain-ai/langgraph
- LiteLLM: https://github.com/BerriAI/litellm
- Qdrant: https://github.com/qdrant/qdrant
- scikit-learn: https://scikit-learn.org
- sentence-transformers: https://www.sbert.net
- kind: https://kind.sigs.k8s.io
- Docker Sandboxes: https://docs.docker.com/ai/sandboxes/

**Dữ liệu**: xem mục 6.
