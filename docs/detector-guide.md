# Hướng dẫn cho người làm anomaly detector

Mục tiêu: một chương trình chạy ngầm, đọc metric của Coffee Shop từ Prometheus, nhận ra lúc "có gì đó khác thường", rồi gửi một cảnh báo cho agent. Agent sẽ tự điều tra nguyên nhân và đề xuất cách sửa; detector không gọi LLM, không sửa cluster.

```text
shop-api ─► Prometheus (:30090) ─┬─► Grafana (:30300)      người xem
                                 └─► detector ─► POST /api/alerts ─► agent ─► người duyệt
```

## 1. Dựng môi trường (một lần)

```bash
bash demo-app/deploy.sh                 # Coffee Shop
bash infra/monitoring/up.sh             # Prometheus + Grafana trong k3s
bash demo-app/open.sh &                 # port-forward :8080 cho web và loadgen
python3 demo-app/loadgen.py             # khách giả, ~3 request/giây. Để chạy suốt.
```

Không có `loadgen` thì mọi metric bằng 0 và không có gì để học. Kiểm tra: `http://127.0.0.1:30090/targets` phải có job `shop` và `cadvisor` ở trạng thái UP; Grafana có dashboard Coffee Shop.

## 2. Năm feature

Định nghĩa ở `ml_models/anomaly_detector/src/features.py` (`FEATURES`), dùng chung cho mọi script để không lệch nhau.

| Feature | Ý nghĩa | Bình thường | Ca lỗi làm nó đổi |
|---|---|---|---|
| `req_rate` | request/giây | ~3 | 09 `traffic-spike` (×10) |
| `error_pct` | % request lỗi 5xx | 0 | 08 `redis-stuck`, 05 `wrong-redis` |
| `latency_p95` | thời gian phản hồi p95, giây | ~0.05 | 07 `slow-release`, 08, 09 |
| `memory_mb` | RAM của `shop-api`, MB | ~40 | 10 `memory-leak` (tăng đều) |
| `redis_up` | `shop-api` nối được Redis | 1 | 08, 05 |

Muốn thêm feature: thêm một câu PromQL vào `FEATURES`, mọi thứ khác tự theo.

## 3. Lấy dữ liệu để train

Chạy `loadgen` ít nhất 60 phút rồi xuất CSV (mỗi dòng = 1 phút):

```bash
cd ml_models/anomaly_detector
mkdir -p data
python -m src.export_metrics --minutes 60 --label NORMAL > data/normal.csv
```

Dữ liệu bất thường có nhãn, mỗi ca chạy 5–10 phút rồi reset:

```bash
bash ../../demo-app/break.sh slow-release;  sleep 300; python -m src.export_metrics --minutes 5 --label ANOMALY > data/slow-release.csv; bash ../../demo-app/reset.sh
bash ../../demo-app/break.sh redis-stuck;   sleep 300; python -m src.export_metrics --minutes 5 --label ANOMALY > data/redis-stuck.csv;  bash ../../demo-app/reset.sh
bash ../../demo-app/break.sh traffic-spike; sleep 300; python -m src.export_metrics --minutes 5 --label ANOMALY > data/traffic-spike.csv
bash ../../demo-app/break.sh memory-leak;   sleep 600; python -m src.export_metrics --minutes 10 --label ANOMALY > data/memory-leak.csv; bash ../../demo-app/reset.sh
```

Thư mục `data/` đã nằm trong `.gitignore`. Lưu ý: dữ liệu từ app khác (Sock Shop...) có "bình thường" khác hẳn, nên model phải học từ chính dữ liệu này.

## 4. Cách detector chạy

`ml_models/anomaly_detector/src/service.py` là điểm chạy thống nhất (mặc định dùng model ML Isolation Forest v2 qua `AnomalyPredictor`, có thể đổi sang mốc thống kê z-score bằng `--mode baseline` hoặc `python -m src.baseline`).

Chạy từ thư mục `ml_models/anomaly_detector/`:
- Chạy thử không gửi (ML): `python -m src.service --dry-run`
- Chạy thật (ML): `python -m src.service`
- Chạy mốc baseline để so sánh: `python -m src.service --mode baseline --dry-run`

## 5. Hợp đồng cảnh báo (không đổi tên trường)

```json
{
  "source": "baseline-detector",
  "namespace": "demo",
  "deployment": "shop-api",
  "metric": "latency_p95",
  "value": 2.1,
  "normal": 0.05,
  "started_at": "2026-12-29T03:15:00+00:00",
  "detail": {"z": 4.1, "rule": "z-score"},
  "snapshot": {"req_rate": 3.2, "error_pct": 0, "latency_p95": 2.1, "memory_mb": 41, "redis_up": 1}
}
```

Backend trả lời (từ A6):

| Mã | Nghĩa | Detector làm gì |
|---|---|---|
| `201 created` | đã mở ca mới, có `thread_id` | ghi log |
| `200 ignored` | deployment này đang có ca mở, hoặc vừa đóng ca chưa hết cooldown | ghi log, cứ gửi tiếp theo lịch |
| `4xx` | cảnh báo sai định dạng | sửa định dạng |

Vì backend tự chặn trùng, detector gửi "thừa" cũng không tốn tiền LLM.

## 6. Đánh giá detector (đưa vào báo cáo)

- **Thời gian phát hiện**: từ lúc `break.sh` đến lúc gửi cảnh báo, cho từng ca 07–10. Baseline cần khoảng 1–2 phút với ca đột ngột.
- **Báo nhầm**: chạy 30 phút chỉ có `loadgen`, đếm số cảnh báo. Baseline mong đợi: 0.
- So model của nhóm với baseline trên cùng hai số đó. Hãy thử cả hai trên cùng dữ liệu, kể cả khi model không hơn: thầy chấm phân tích, không chấm "thắng".

## 7. Đừng làm

- Đừng gọi LLM trực tiếp, đừng `kubectl` gì cả: detector chỉ đọc Prometheus và gửi cảnh báo.
- Đừng train trên dữ liệu có sẵn ca lỗi mà không nhãn, "bình thường" sẽ bị lệch.
- Đừng hạ `--confirm` xuống 1 trừ khi đo được báo nhầm vẫn bằng 0.
