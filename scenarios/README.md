# Scenarios — Bộ đề ca lỗi Kubernetes (`scenarios/`)

Thư mục này chứa bộ kịch bản lỗi có đáp án (**ground truth**) dùng cho:
- **`injector/`**: tạo lỗi có kiểm soát trên `kind`/`k3s` và chụp events/describe làm dữ liệu train cho **Issue Classifier** (`data/samples.jsonl`).
- **`eval/`**: chạy đánh giá tự động agent và chấm điểm bằng **LLM-as-judge**.

---

## 1. Cấu trúc & Quy ước

```text
scenarios/
├── README.md
├── 01-nodeselector/
│   ├── break.yaml      # Manifest tạo lỗi
│   ├── fix.yaml        # Manifest đã sửa chuẩn (tham khảo & dry-run)
│   └── expected.yaml   # Đáp án (nhãn gốc, dấu hiệu lỗi, nguyên nhân, cách sửa)
└── ...
```

**Quy ước bắt buộc:**
- **Namespace:** luôn dùng `demo`.
- **Tên trung tính:** đặt `metadata.name` là `svc-01`, `svc-02`, … (tuyệt đối không đặt tên gợi ý lỗi như `oom-app` để tránh lộ đáp án cho LLM và tránh data leakage).
- **Label chung:** mọi tài nguyên trong `break.yaml` / `fix.yaml` đều gắn `created-by: sre-eval` để dọn dẹp sạch bằng 1 lệnh.
- **Image nhẹ:** ưu tiên `nginx:1.27`, `busybox:1.36`, `alpine:3.20` với `requests` nhỏ (`cpu: 10m`, `memory: 16Mi`).
- **Bộ 15 nhãn `category` chuẩn:** `IMAGE_NOT_FOUND`, `IMAGE_PULL_AUTH`, `BAD_COMMAND_OR_ARGS`, `MISSING_CONFIG`, `MISSING_SECRET`, `PROBE_FAILURE`, `OOM_KILLED`, `CPU_OR_MEMORY_PRESSURE`, `SCHEDULING_CONSTRAINT`, `VOLUME_MOUNT_OR_PVC`, `SERVICE_SELECTOR_OR_PORT`, `DNS_FAILURE`, `NETWORK_POLICY`, `RBAC_FORBIDDEN`, `APP_DEPENDENCY_FAILURE`.

---

## 2. Cấu trúc 3 file `.yaml` mẫu

### `break.yaml` — Đề bài (tạo lỗi)
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: svc-01
  namespace: demo
  labels: {created-by: sre-eval, app: svc-01}
spec:
  replicas: 1
  selector:
    matchLabels: {app: svc-01}
  template:
    metadata:
      labels: {created-by: sre-eval, app: svc-01}
    spec:
      nodeSelector: {disktype: ssd}          # ← phần cố tình gài lỗi
      containers:
        - name: app
          image: nginx:1.27
          resources:
            requests: {cpu: 10m, memory: 16Mi}
            limits: {memory: 128Mi}
```

### `fix.yaml` — Đáp án mẫu (bản đã sửa)
Giống `break.yaml`, nhưng đã gỡ/sửa phần gây lỗi (ví dụ xoá `nodeSelector: {disktype: ssd}` hoặc bổ sung ConfigMap/Secret thiếu) để Pod lên **`Running (1/1)`**.

### `expected.yaml` — Ground truth cho Classifier & Eval
```yaml
id: 01-nodeselector                          # trùng tên thư mục
category: SCHEDULING_CONSTRAINT              # 1 trong 15 nhãn chuẩn
difficulty: easy                             # easy | medium | hard
namespace: demo
target_kind: Deployment                      # khớp kind trong break.yaml
target_name: svc-01                          # khớp metadata.name trong break.yaml
expected_failure_signals:                    # từ khoá thấy ở STATUS / Events để biết lỗi đã "chín"
  - Unschedulable
  - FailedScheduling
root_cause: "Deployment yêu cầu nodeSelector disktype=ssd không khớp node nào trong cluster."
root_cause_keywords:
  - nodeSelector
  - disktype
  - FailedScheduling
acceptable_fixes:                            # các hướng sửa hợp lệ được chấp nhận khi chấm
  - remove_node_selector
  - patch_deployment_remove_nodeselector
```

---

## 3. Luồng xử lý cho từng ca lỗi

### A. Khi thêm một ca lỗi mới (kiểm chứng thủ công trên `kind`/`k3s`)
1. **Tạo thư mục** `scenarios/<stt>-<tên-ngắn>/` và viết `break.yaml`.
2. **Apply lỗi & quan sát thực tế** (chờ 15–30 giây):
   ```bash
   kubectl apply -f scenarios/01-nodeselector/break.yaml
   kubectl get pods -n demo
   kubectl describe pod -n demo -l app=svc-01
   ```
3. **Điền `expected.yaml`** dựa trên đúng từ khoá lỗi vừa thấy ở `STATUS` / `Events`.
4. **Viết & test `fix.yaml`** để chắc chắn ca lỗi sửa được về `Running (1/1)`:
   ```bash
   kubectl apply -f scenarios/01-nodeselector/fix.yaml
   kubectl get pods -n demo
   ```
5. **Dọn sạch cluster** trước khi sang ca tiếp theo:
   ```bash
   kubectl delete -n demo -l created-by=sre-eval deploy,svc,cm,secret,pvc,netpol,role,rolebinding,sa
   ```

### B. Khi chạy tự động trong `injector/` và `eval/`
```text
apply break.yaml
   ↓
chờ thấy expected_failure_signals (lỗi "chín", timeout 60s)
   ↓
[injector] chụp describe/events + _normalize() + gắn category → data/samples.jsonl
[eval]     gọi agent (/api/query → approve) → kiểm tra target Running 1/1 → LLM-as-judge chấm root_cause
   ↓
dọn sạch tài nguyên có label created-by=sre-eval → sang ca kế tiếp
```
