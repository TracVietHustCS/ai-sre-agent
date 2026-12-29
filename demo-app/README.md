# Demo App: Coffee Shop (`demo-app/`)

Ứng dụng web thu nhỏ chạy thật trên Kubernetes (namespace `demo`) để trình diễn **AI SRE Agent** trực quan mà không cần build Docker image hay dựng registry.

- **Bên trái (`http://localhost:8080`)**: Coffee Shop — tự kiểm tra `/api/health` mỗi **2 giây**, tự đổi **Xanh ↔ Đỏ** không cần F5.
- **Bên phải (`http://localhost:8501`)**: Dashboard `agent-interface` — tự nhìn thấy 3 pod `redis`, `shop-api`, `shop-web` trong namespace `demo`.

## 1. Kiến trúc 3 tầng

```text
Trình duyệt (:8080) ──► shop-web (nginx:1.27) ──► shop-api (python:3.12-slim) ──► redis (redis:7)
                         (HTML/CSS/JS thuần)       (Python stdlib + RESP TCP)       (Lưu số đơn)
```

Toàn bộ mã nguồn (`index.html`, `nginx.conf`, `api.py`) được đóng gói trong `ConfigMap` (`shop-code`), chỉ cần `kubectl apply` là chạy.

## 2. Danh sách file (Changeset)

```text
demo-app/
├── README.md                     # Tài liệu & changeset này
├── deploy.sh                     # Dựng toàn bộ app vào namespace demo
├── open.sh                       # Giữ port-forward :8080 tự nối lại khi rớt
├── break.sh                      # Chạy kịch bản lỗi theo tên (bad-release, ...)
├── reset.sh                      # Reset shop-config & shop-api (KHÔNG ngắt :8080)
├── cleanup.sh                    # Xóa sạch Coffee Shop khỏi namespace demo
├── manifests/
│   ├── 00-configmap-code.yaml    # Chứa nginx.conf, api.py, index.html
│   ├── 01-shop-config.yaml       # ConfigMap shop-config (SHOP_NAME)
│   ├── 02-redis.yaml             # Deployment + Service redis (:6379)
│   ├── 03-shop-api.yaml          # Deployment + Service shop-api (:8000)
│   └── 04-shop-web.yaml          # Deployment + Service shop-web (:80)
└── faults/
    ├── 01-bad-release.sh         # APP_VERSION=v2, FAIL_ON_BOOT=1 -> CrashLoopBackOff
    ├── 02-missing-config.sh      # Xóa shop-config -> CreateContainerConfigError
    ├── 03-bad-probe.sh           # readinessProbe -> /healthzz (0/1 Ready)
    ├── 04-oom-report.sh          # Hạ memory limit xuống 48Mi (bấm Tạo báo cáo -> OOMKilled)
    ├── 05-wrong-redis.sh         # REDIS_HOST=redis-cache -> lỗi kết nối Redis
    └── 06-payment-down.sh        # Bật PAYMENT_URL=http://payment.example:443/pay
```

### Tinh chỉnh quan trọng đã áp dụng trong `03-shop-api.yaml`
- **`strategy: type: Recreate`**: tắt Pod `shop-api` cũ trước khi bật Pod mới để tránh `RollingUpdate` giữ Pod cũ đang sống làm web không chuyển sang banner đỏ.
- **`terminationGracePeriodSeconds: 1`**: giảm thời gian chờ tắt Pod cũ từ 30 giây xuống 1 giây, giúp banner đỏ hiện chỉ sau ~4 giây khi chạy `break.sh`.

## 3. Cách chạy demo

### Bước 1: Dựng app và mở web (1 lần)
```bash
bash demo-app/deploy.sh
bash demo-app/open.sh
```
Hoặc chạy ngầm để dùng chung 1 terminal:
```bash
nohup bash demo-app/open.sh >/tmp/shop-web.log 2>&1 &
```
Mở trình duyệt tại `http://localhost:8080` (đặt cạnh `http://localhost:8501`).

Tuỳ chọn, cho các ca 7–10 và detector: `bash infra/monitoring/up.sh` (Prometheus `:30090`, Grafana `:30300`) rồi `python3 demo-app/loadgen.py` để có traffic nền.

### Bước 2: Kịch bản 6 ca lỗi (`bash demo-app/break.sh <tên>`)

| Ca | Lệnh | Trên web `:8080` | Hành động kỳ vọng của Agent |
| :--- | :--- | :--- | :--- |
| **#1 `bad-release`** *(demo chính)* | `bash demo-app/break.sh bad-release` | Banner đỏ (~4s), mất menu (`CrashLoopBackOff`) | Đề xuất `rollout_undo` (`v2 → v1`) |
| **#2 `missing-config`** *(demo chính)* | `bash demo-app/break.sh missing-config` | Banner đỏ, mất kết nối API (`CreateContainerConfigError`) | Đề xuất `create_configmap` (có cảnh báo giá trị đoán) |
| **#3 `bad-probe`** | `bash demo-app/break.sh bad-probe` | Pod vẫn `Running` nhưng `0/1 Ready`, banner đỏ | Sửa `readinessProbe` về `/healthz` |
| **#4 `oom-report`** | `bash demo-app/break.sh oom-report` | Web xanh — bấm **"Tạo báo cáo"** bị `OOMKilled` | Tăng memory limit cho `shop-api` |
| **#5 `wrong-redis`** | `bash demo-app/break.sh wrong-redis` | Banner đỏ báo lỗi Redis; đặt đơn lỗi | Sửa `REDIS_HOST` về `redis` |
| **#6 `payment-down`** *(demo chính)* | `bash demo-app/break.sh payment-down` | Web xanh — bấm **"Đặt 1 ly"** báo `payment unavailable` | Báo `Escalated` (lỗi ngoài cluster) |

### Bước 2b: 4 ca chỉ thấy qua metric (cần `infra/monitoring` + `loadgen`)

Pod vẫn `Running`, nút Heal không hiện. Đây là các ca cho anomaly detector tự mở ca (xem `docs/detector-guide.md`). Trước khi chạy: `bash infra/monitoring/up.sh` và `python3 demo-app/loadgen.py` (khách giả, để metric có nền bình thường).

| Ca | Lệnh | Trên Grafana | Hành động kỳ vọng của Agent |
| :--- | :--- | :--- | :--- |
| **#7 `slow-release`** | `bash demo-app/break.sh slow-release` | `p95` từ `0.05s` lên `~2s`, có deploy mới | `rollout_undo` |
| **#8 `redis-stuck`** | `bash demo-app/break.sh redis-stuck` | `p95 ~2s`, error tăng, `redis_up=0`, không có deploy | `rollout_restart redis`, không rollback |
| **#9 `traffic-spike`** | `bash demo-app/break.sh traffic-spike` | request rate ×10, `p95` tăng | `escalate` |
| **#10 `memory-leak`** | `bash demo-app/break.sh memory-leak` | memory tăng đều 20 MB/phút | `rollout_undo` trước khi OOMKilled |

`shop-api` xuất metric Prometheus ở `/metrics` (tự đếm bằng stdlib): số request theo path/status, histogram thời gian phản hồi, `shop_redis_up`, `shop_info{version}`.

### Bước 3: Reset giữa các ca & Dọn dẹp cuối buổi
```bash
# Đổi sang ca khác (nhanh ~3s, giữ nguyên shop-web, redis và cổng :8080)
bash demo-app/reset.sh

# Dọn sạch hoàn toàn khi kết thúc buổi demo
bash demo-app/cleanup.sh
```

## 4. Kết quả kiểm chứng trên `kind`

- `GET /api/health`: `200 OK` (`ok: true`, `version: v1`, `redis: true`).
- `GET /api/menu`: trả đủ 4 món.
- `POST /api/order`: tăng đơn thật trong Redis (`0 → 1`).
- `POST /api/report`: cấp phát thật `83886080` bytes (~80Mi RAM).
- Ca `#1 bad-release`: `/api/health` trả `502` (banner đỏ) sau ~4 giây; `reset.sh` đưa về `ok: true`, giữ nguyên `orders: 1` và không làm đứt `localhost:8080`.
- Ca `#2 missing-config`: xóa `shop-config` + restart `shop-api` thành công.
- Ca `#6 payment-down`: `/api/health` xanh, `POST /api/order` báo lỗi `payment unavailable: connection refused http://payment.example:443/pay`.

## 5. Lưu ý khi tích hợp với `ai-sre-agent`
- Toàn bộ tài nguyên đặt trong namespace **`demo`** để khớp với `AGENT_WRITE_NAMESPACES=demo`.
- Nếu `agent-backend` (`:8000`) chạy quá lâu hoặc sau khi đổi `kubeconfig` bị báo `SSLError FileNotFound`, cần khởi động lại `agent-backend` để nạp lại cấu hình Kubernetes mới.
