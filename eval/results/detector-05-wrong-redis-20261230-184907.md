# Báo cáo chạy lại wrong-redis trên k3s

Thời gian đo: 2026-12-30T18:49:07+07:00 đến 2026-12-30T18:51:51+07:00.

## Phương pháp

Tạo tải nền bằng `demo-app/loadgen.py --rate 3`. Đọc Prometheus mỗi 30 giây. Dùng `AnomalyPredictor`, `adapt_predictor_scaler` và `evaluate_ml` giống detector hiện tại; hiệu chỉnh từ một phút dữ liệu bình thường trước phép đo, điền 0 cho feature bị thiếu. Điều kiện ghi `alert_eligible` giống service: điểm làm mượt vượt ngưỡng hai lần liên tiếp, cách lần ghi trước ít nhất 120 giây. Bài đo ghi điều kiện gửi, không POST `/api/alerts`.

Model threshold: 0.454153. Số mốc lịch sử: 7. Feature hiệu chỉnh: 9. Feature bỏ qua: không. Artifact model dùng 9 feature: CPU, RAM, memory failure, lưu lượng mạng nhận/gửi, lỗi mạng nhận/gửi, gói mạng rơi khi nhận/gửi và `req_rate`. `latency_avg` được thu thập nhưng không nằm trong 9 feature mà model này chấm điểm.
Đổi `REDIS_HOST` sang `redis-cache`: 2026-12-30T18:50:08+07:00. Khôi phục `redis`: 2026-12-30T18:51:51+07:00.

## Số liệu theo thời gian

| Thời gian | Giai đoạn | Raw score | Smoothed | Top feature | Giá trị / mốc | z | req/s | Độ trễ TB (s) | Redis up | 5xx/s | Đủ điều kiện alert |
|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---|
| 18:49:07 | normal | 0.4179 | 0.4179 | — | 4450.5919 / 3926.1951 | 1.8000 | 3.4668 | 0.0019 | 1.0000 | — | không |
| 18:49:38 | normal | 0.4150 | 0.4165 | — | 3598.5951 / 4818.9359 | -3.5200 | 3.2001 | 0.0020 | 1.0000 | — | không |
| 18:50:08 | normal | 0.4033 | 0.4121 | — | 0.0045 / 0.0049 | -0.8000 | 3.2223 | 0.0019 | 1.0000 | — | không |
| 18:50:13 | wrong-redis | 0.4034 | 0.4099 | — | 3.2223 / 3.3556 | -0.7900 | 3.2223 | 0.0019 | 1.0000 | — | không |
| 18:50:43 | wrong-redis | 0.7361 | 0.4751 | memory_working_set_mb | 37.2969 / 16.9883 | 23.9100 | 1.7874 | 0.2497 | 0.0000 | 0.0554 | không |
| 18:51:13 | wrong-redis | 0.5629 | 0.4898 | memory_working_set_mb | 37.2969 / 16.9883 | 23.9100 | 0.6792 | 1.3392 | 0.0000 | 0.0667 | có |
| 18:51:43 | wrong-redis | 0.5629 | 0.5002 | memory_working_set_mb | 37.2969 / 16.9883 | 23.9100 | 0.6889 | 1.4217 | 0.0000 | 0.0667 | không |
| 18:51:51 | restored | 0.5629 | 0.5080 | memory_working_set_mb | 37.2969 / 16.9883 | 23.9100 | 0.6889 | 1.4217 | 0.0000 | 0.0667 | không |

## Kết luận từ phép đo

Số mốc đủ điều kiện gửi alert khi bình thường: 0. Khi sai Redis: 1.
Log `ERROR: redis` trên pod sai cấu hình: 20 dòng.

Điểm bất thường khi bình thường là 0.417944, 0.416465 và 0.412084, đều dưới ngưỡng 0.454153. Sau khi đổi `REDIS_HOST`, điểm đầu tiên lúc 18:50:13 vẫn dưới ngưỡng vì Prometheus còn hiển thị trạng thái của pod cũ. Lúc 18:50:43, `shop_redis_up` xuống 0, HTTP 5xx đạt 0.0554 request/giây và điểm làm mượt tăng lên 0.475139 (lần vượt ngưỡng thứ nhất). Lúc 18:51:13, điểm làm mượt là 0.489762 (lần thứ hai), nên theo logic detector đây là mốc gửi alert. Nó xảy ra 65 giây sau khi đổi cấu hình và 30 giây sau mốc bất thường đầu tiên.

Ở mốc gửi alert, detector gắn `memory_working_set_mb` làm feature lệch chuẩn hóa lớn nhất: 37.2969 MB so với mốc hiệu chỉnh 16.9883 MB, z = +23.91. `req_rate` giảm từ khoảng 3.2–3.5 xuống 0.6792 request/giây. `latency_avg` tăng từ khoảng 0.002 lên 1.3392 giây nhưng không tham gia điểm của artifact model đang dùng. `shop_redis_up = 0` và 5xx tăng là bằng chứng Redis lỗi, không phải đầu vào model.

Kiểm tra độ nhạy tại mốc 18:51:13: thay riêng giá trị RAM trong snapshot bằng mốc 16.9883 MB làm raw score giảm từ 0.562880 xuống 0.409945. Đây là phép thử một biến trên model đã huấn luyện, cho thấy RAM ảnh hưởng lớn đến điểm. Khi thay RAM bằng mốc trong toàn chuỗi, điểm làm mượt tại 18:51:13 vẫn là 0.455029, cao hơn ngưỡng một chút. Do đó không thể quy cảnh báo chỉ cho RAM. Việc đổi cấu hình đã tạo pod mới; phép đo này không tách riêng ảnh hưởng của việc thay pod khỏi lỗi kết nối Redis.

Sau khi khôi phục `REDIS_HOST=redis`, kiểm tra mới cho thấy API `ok=true`, Redis kết nối được và Prometheus ghi `shop_redis_up=1`. Dòng `restored` trong bảng là snapshot Prometheus ngay sau rollout, vẫn còn số liệu pod cũ.

`Top feature` là feature có độ lệch chuẩn hóa tuyệt đối lớn nhất. Ngưỡng áp dụng cho `smoothed_score` tổng hợp, không áp dụng cho riêng feature đó. `shop_redis_up` và HTTP 5xx được đo để đối chiếu nhưng không nằm trong đầu vào của model.

Lỗi khi chạy: không.

## Dữ liệu gốc (JSON)

```json
{
  "adaptation": {
    "adapted": {
      "cpu_usage_cores": {
        "mean": 0.004897,
        "scale": 0.000553,
        "n": 7
      },
      "memory_working_set_mb": {
        "mean": 16.988281,
        "scale": 0.849414,
        "n": 7
      },
      "memory_failure_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_bps": {
        "mean": 3926.195136,
        "scale": 291.58386,
        "n": 7
      },
      "network_transmit_bps": {
        "mean": 4818.935945,
        "scale": 346.664941,
        "n": 7
      },
      "network_receive_error_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_transmit_error_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "network_receive_drop_rate": {
        "mean": 0.0,
        "scale": 1.0,
        "n": 7
      },
      "req_rate": {
        "mean": 3.355556,
        "scale": 0.167778,
        "n": 7
      }
    },
    "skipped": [],
    "history_rows": 7
  },
  "rows": [
    {
      "time": "2026-12-30T18:49:07+07:00",
      "phase": "normal",
      "hit": false,
      "streak": 0,
      "alert_eligible": false,
      "feature": "",
      "feature_value": 4450.59187645576,
      "feature_normal": 3926.1951,
      "feature_z": 1.8,
      "raw_score": 0.417944,
      "smoothed_score": 0.417944,
      "threshold": 0.454153,
      "redis_up": 1.0,
      "http_5xx_rate": null,
      "metrics": {
        "cpu_usage_cores": 0.004302908526896922,
        "memory_working_set_mb": 16.98828125,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4450.59187645576,
        "network_transmit_bps": 5413.803005647554,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.466820747588782,
        "latency_avg": 0.001860892429296002
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:49:38+07:00",
      "phase": "normal",
      "hit": false,
      "streak": 0,
      "alert_eligible": false,
      "feature": "",
      "feature_value": 3598.595086647896,
      "feature_normal": 4818.9359,
      "feature_z": -3.52,
      "raw_score": 0.414985,
      "smoothed_score": 0.416465,
      "threshold": 0.454153,
      "redis_up": 1.0,
      "http_5xx_rate": null,
      "metrics": {
        "cpu_usage_cores": 0.004058774338381522,
        "memory_working_set_mb": 17.046875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 3000.6142503073324,
        "network_transmit_bps": 3598.595086647896,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.200142228543491,
        "latency_avg": 0.0019960928334512573
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:50:08+07:00",
      "phase": "normal",
      "hit": false,
      "streak": 0,
      "alert_eligible": false,
      "feature": "",
      "feature_value": 0.004454274064915631,
      "feature_normal": 0.0049,
      "feature_z": -0.8,
      "raw_score": 0.403322,
      "smoothed_score": 0.412084,
      "threshold": 0.454153,
      "redis_up": 1.0,
      "http_5xx_rate": null,
      "metrics": {
        "cpu_usage_cores": 0.004454274064915631,
        "memory_working_set_mb": 17.04296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4126.559714795008,
        "network_transmit_bps": 5027.697792403675,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.2222938287517504,
        "latency_avg": 0.0018734224139138702
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:50:13+07:00",
      "phase": "wrong-redis",
      "hit": false,
      "streak": 0,
      "alert_eligible": false,
      "feature": "",
      "feature_value": 3.2222938287517504,
      "feature_normal": 3.3556,
      "feature_z": -0.79,
      "raw_score": 0.403382,
      "smoothed_score": 0.409908,
      "threshold": 0.454153,
      "redis_up": 1.0,
      "http_5xx_rate": null,
      "metrics": {
        "cpu_usage_cores": 0.0046555442473524946,
        "memory_working_set_mb": 17.046875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 4129.064812738282,
        "network_transmit_bps": 4995.738954922627,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 3.2222938287517504,
        "latency_avg": 0.0018734224139138702
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:50:43+07:00",
      "phase": "wrong-redis",
      "hit": true,
      "streak": 1,
      "alert_eligible": false,
      "feature": "memory_working_set_mb",
      "feature_value": 37.296875,
      "feature_normal": 16.9883,
      "feature_z": 23.91,
      "raw_score": 0.73606,
      "smoothed_score": 0.475139,
      "threshold": 0.454153,
      "redis_up": 0.0,
      "http_5xx_rate": 0.055404444444444444,
      "metrics": {
        "cpu_usage_cores": 0.014665399792235757,
        "memory_working_set_mb": 37.296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 2791.1022281735623,
        "network_transmit_bps": 3234.385701407963,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 1.787448888888889,
        "latency_avg": 0.2497255475874497
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:51:13+07:00",
      "phase": "wrong-redis",
      "hit": true,
      "streak": 2,
      "alert_eligible": true,
      "feature": "memory_working_set_mb",
      "feature_value": 37.296875,
      "feature_normal": 16.9883,
      "feature_z": 23.91,
      "raw_score": 0.56288,
      "smoothed_score": 0.489762,
      "threshold": 0.454153,
      "redis_up": 0.0,
      "http_5xx_rate": 0.06671429325466496,
      "metrics": {
        "cpu_usage_cores": 0.0011037155088903477,
        "memory_working_set_mb": 37.296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 411.9750000000001,
        "network_transmit_bps": 489.6250000000001,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.6791987051276354,
        "latency_avg": 1.3392304617394208
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:51:43+07:00",
      "phase": "wrong-redis",
      "hit": true,
      "streak": 3,
      "alert_eligible": false,
      "feature": "memory_working_set_mb",
      "feature_value": 37.296875,
      "feature_normal": 16.9883,
      "feature_z": 23.91,
      "raw_score": 0.56288,
      "smoothed_score": 0.500208,
      "threshold": 0.454153,
      "redis_up": 0.0,
      "http_5xx_rate": 0.06666962976132272,
      "metrics": {
        "cpu_usage_cores": 0.0008974824175199984,
        "memory_working_set_mb": 37.296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 702.0053415418043,
        "network_transmit_bps": 805.033724141053,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.6889195075336682,
        "latency_avg": 1.4217145276458225
      },
      "filled_zero_features": []
    },
    {
      "time": "2026-12-30T18:51:51+07:00",
      "phase": "restored",
      "hit": true,
      "streak": 4,
      "alert_eligible": false,
      "feature": "memory_working_set_mb",
      "feature_value": 37.296875,
      "feature_normal": 16.9883,
      "feature_z": 23.91,
      "raw_score": 0.56288,
      "smoothed_score": 0.508042,
      "threshold": 0.454153,
      "redis_up": 0.0,
      "http_5xx_rate": 0.06666962976132272,
      "metrics": {
        "cpu_usage_cores": 0.0009125181058396466,
        "memory_working_set_mb": 37.296875,
        "memory_failure_rate": 0.0,
        "network_receive_bps": 544.4645499066427,
        "network_transmit_bps": 620.1067841018175,
        "network_receive_error_rate": 0.0,
        "network_transmit_error_rate": 0.0,
        "network_receive_drop_rate": 0.0,
        "network_transmit_drop_rate": 0.0,
        "disk_io_rate": null,
        "disk_write_rate": null,
        "req_rate": 0.6889195075336682,
        "latency_avg": 1.4217145276458225
      },
      "filled_zero_features": []
    }
  ],
  "alert_eligible": [
    {
      "time": "2026-12-30T18:51:13+07:00",
      "phase": "wrong-redis",
      "feature": "memory_working_set_mb",
      "detail": {
        "rule": "isolation-forest-v2",
        "value": 37.296875,
        "normal": 16.9883,
        "z_scaled": 23.91,
        "raw_score": 0.56288,
        "smoothed_score": 0.489762,
        "threshold": 0.454153,
        "window_filled": 6,
        "smoothing_window": 12
      }
    }
  ]
}
```
