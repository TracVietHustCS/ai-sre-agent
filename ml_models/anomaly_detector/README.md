# Anomaly Detector Handoff Package (IF v2 — D-008)

Gói bàn giao mô hình **Isolation Forest v2** (`2026-12-30_rs_anomic_if_v2`) dành cho hệ thống `SRE_AI` (`k8s_ai_agent`).

## 1. Cấu trúc thư mục

```text
anomaly_detector/
├── README.md
├── requirements.txt
├── models/
│   └── 2026-12-30_rs_anomic_if_v2/
│       ├── detector.joblib      # Bundle: Detector (IF + threshold), StandardScaler, feature_names, smoothing_window=12
│       ├── metadata.json        # Cấu hình, tham số scaler, SHA-256, runtime versions
│       └── requirements.txt     # Phiên bản thư viện tương thích
├── src/
│   ├── __init__.py
│   ├── features.py              # 13 PromQL query đọc metric từ Prometheus cho shop-api
│   ├── export_metrics.py        # CLI xuất metric từ Prometheus ra CSV/JSON
│   ├── baseline.py              # Baseline thống kê z-score + hợp đồng build_alert/send_alert
│   ├── service.py               # Runner đồng bộ: Prometheus -> ML (IF v2) / baseline -> POST /api/alerts
│   ├── detector.py              # Bắt buộc import được khi joblib.load()
│   ├── train_if_v2.py           # Chứa causal_moving_average()
│   ├── predict.py               # Helper suy luận streaming & batch (khuyến nghị dùng)
│   ├── data.py                  # Schema loader cho JSON 15 trường
│   ├── split_pipeline.py        # Pipeline chia dữ liệu D-006 (tham khảo/tái lập)
│   └── train.py                 # Bản train D-007 lịch sử
└── tests/
    ├── test_baseline.py
    ├── test_service.py
    ├── test_detector.py
    ├── test_split_pipeline.py
    ├── test_train_if_v2.py
    └── test_predict.py
```

## 2. Hợp đồng đầu vào & Đầu ra

Mô hình yêu cầu đúng **9 metric số hữu hạn** (đo theo cửa sổ ~60s trên lưới 5s, không chứa `null`/`NaN`/`Inf`/`bool`):

1. `cpu_usage_cores`
2. `memory_working_set_mb`
3. `memory_failure_rate`
4. `network_receive_bps`
5. `network_transmit_bps`
6. `network_receive_error_rate`
7. `network_transmit_error_rate`
8. `network_receive_drop_rate`
9. `req_rate`

- **Preprocessing**: `StandardScaler` fit chỉ trên 35.060 mẫu `NORMAL` train (đã đóng gói sẵn bên trong `detector.joblib` và `metadata.json`).
- **Scoring**: `raw_score = -IsolationForest.score_samples(x_scaled)` (càng cao càng bất thường).
- **Smoothing**: Trung bình trượt nhân quả `causal_moving_average` với **`smoothing_window = 12`** (tối đa 12 điểm gần nhất của cùng một stream/chuỗi).
- **Threshold**: **`0.45415279832978567`** (`smoothed_score > threshold` → `ANOMALY`, ngược lại → `NORMAL`).

## 3. Ví dụ sử dụng (Inference)

Đảm bảo thư mục `anomaly_detector/` nằm trong `PYTHONPATH` (để Python tìm thấy gói `src.detector`):

```python
from src.predict import AnomalyPredictor

predictor = AnomalyPredictor("models/2026-12-30_rs_anomic_if_v2/detector.joblib")

# 1) Suy luận real-time (streaming) — tự động giữ buffer 12 điểm gần nhất theo từng stream_id
res = predictor.predict_one(
    {
        "cpu_usage_cores": 0.0007,
        "memory_working_set_mb": 976.0,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 330000.0,
        "network_transmit_bps": 490000.0,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "req_rate": 1.5,
    },
    stream_id="cluster-prod",
)
print(res)
# {'raw_score': ..., 'smoothed_score': ..., 'threshold': 0.45415279832978567,
#  'is_anomaly': False, 'label': 'NORMAL', 'window_filled': 1, 'smoothing_window': 12}

# 2) Suy luận theo lô (batch)
batch_res = predictor.predict_batch(records_list, group_ids=["cluster-prod"] * len(records_list))
```

### Chạy detector service (Prometheus → ML / Baseline → `POST /api/alerts`)

Chạy từ thư mục `ml_models/anomaly_detector/`:

```bash
# Chạy model ML Isolation Forest v2 (chỉ in, chưa gửi cảnh báo)
python -m src.service --dry-run

# Chạy trên cluster có thang đo khác RobotShop (vd shop-api ~40MB RAM): tự hiệu chỉnh scaler theo 30 phút bình thường
python -m src.service --adapt-normal --dry-run

# Chạy thật, gửi cảnh báo tới agent-backend (:8000)
python -m src.service --adapt-normal

# So sánh với baseline thống kê z-score
python -m src.service --mode baseline --dry-run
# hoặc: python -m src.baseline --dry-run

# Xuất dữ liệu metric từ Prometheus ra CSV/JSON
python -m src.export_metrics --minutes 60 --label NORMAL > data/normal.csv
```

## 4. Chỉ số đã xác minh & Lưu ý quan trọng

- **Validation (8.157 dòng; 7.257 NORMAL / 900 ANOMALY)**:
  - ROC-AUC: `0.998528` | Average Precision: `0.984657`
  - Threshold: `0.454153` | FPR: `0.91%` (66/7.257) | Recall: `99.00%` (891/900) | F1: `0.9596`
  - Per-family recall: `packet_loss` 296/300 (`98.67%`), `response_delay` 595/600 (`99.17%`).
- **Chẩn đoán riêng (`high-load-1500`, 573 dòng)**: phát hiện 573/573 (`100.00%`).
- **Giới hạn & Lưu ý tích hợp**:
  1. **Tập held-out `test` (8.235 dòng) chưa được đánh giá**: các chỉ số trên là kết quả validation calibration.
  2. **Xung đột namespace `src`**: giống `classifier/` và `router/`, artifact `detector.joblib` tham chiếu `src.detector`. Nếu load cả 3 model trong cùng một tiến trình Python, cần tách namespace import hoặc chạy service/worker riêng.
  3. **Domain shift**: mô hình được train trên hệ thống tổng hợp 10 service cAdvisor của RobotShop (RS-Anomic). Khi gắn vào cluster Kubernetes thực tế (`shop-api` / production), cần kiểm tra lại phân bố metric và hiệu chỉnh ngưỡng nếu phân bố `NORMAL` khác biệt.
