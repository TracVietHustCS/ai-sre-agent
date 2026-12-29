#!/usr/bin/env python3
"""Khách hàng giả cho Coffee Shop: gửi request đều đặn để metric có "trạng thái bình thường".

python3 demo-app/loadgen.py                      # ~3 request/giây, chạy tới khi Ctrl+C
python3 demo-app/loadgen.py --rate 30 --seconds 300   # ca 09: tăng tải 10 lần trong 5 phút

Không cần thư viện ngoài. Mặc định gọi http://127.0.0.1:8080 (port-forward của demo-app/open.sh).
"""
import argparse
import random
import sys
import time
import urllib.error
import urllib.request

# Tỉ lệ các loại request: khách xem menu nhiều, đặt hàng ít hơn, trang web tự hỏi health.
MIX = [("GET", "/api/menu", 5), ("GET", "/api/health", 3), ("POST", "/api/order", 2)]


def one_request(base: str, method: str, path: str) -> tuple[int, float]:
    req = urllib.request.Request(base + path, method=method)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
            return resp.status, time.monotonic() - t0
    except urllib.error.HTTPError as exc:
        return exc.code, time.monotonic() - t0
    except Exception:
        return 0, time.monotonic() - t0          # 0 = không nối được


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--rate", type=float, default=3.0, help="request mỗi giây (trung bình)")
    ap.add_argument("--seconds", type=float, default=0, help="chạy bao lâu; 0 = tới khi Ctrl+C")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    choices = [(m, p) for m, p, w in MIX for _ in range(w)]
    stop = time.monotonic() + a.seconds if a.seconds else None
    n = errors = 0
    last_report = time.monotonic()
    try:
        while stop is None or time.monotonic() < stop:
            method, path = random.choice(choices)
            status, dt = one_request(a.base, method, path)
            n += 1
            if status == 0 or status >= 500:
                errors += 1
            if not a.quiet and time.monotonic() - last_report >= 10:
                print(
                    f"{time.strftime('%H:%M:%S')} sent={n} errors={errors} last={method} {path} -> {status} {dt*1000:.0f}ms",
                    flush=True,
                )
                last_report = time.monotonic()
            # khoảng nghỉ ngẫu nhiên quanh 1/rate, để traffic không đều tăm tắp
            time.sleep(random.uniform(0.3, 1.7) / a.rate)
    except KeyboardInterrupt:
        pass
    print(f"done: sent={n} errors={errors}", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
