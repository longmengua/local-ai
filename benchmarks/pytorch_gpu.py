"""Run a real Blackwell CUDA kernel benchmark in the isolated torch environment."""
import json
import sys
import time
from pathlib import Path


def benchmark():
    import torch

    result = {"torch": torch.__version__, "cuda": torch.version.cuda,
              "available": torch.cuda.is_available(), "architectures": torch.cuda.get_arch_list()}
    if not result["available"]:
        return {**result, "status": "FAIL", "reason": "CUDA unavailable"}
    result.update(name=torch.cuda.get_device_name(), capability=torch.cuda.get_device_capability(),
                  bf16_supported=torch.cuda.is_bf16_supported(), matmul={})
    # 沿用相同尺寸和輸入，先暖機再比較各 dtype 的計算時間與誤差。
    size = 1024
    cpu_input = torch.rand(size, size)
    cpu_input @ cpu_input
    start = time.perf_counter()
    for _ in range(5):
        cpu_input @ cpu_input
    result["cpu_fp32_ms"] = (time.perf_counter() - start) * 200
    torch.cuda.reset_peak_memory_stats()
    initial = torch.cuda.memory_allocated()
    for dtype, tolerance in ((torch.float32, 0.001), (torch.float16, 0.002), (torch.bfloat16, 0.01)):
        x = cpu_input.to(dtype=dtype, device="cuda")
        expected = x.cpu().float()
        expected = expected @ expected
        actual = x @ x
        # CUDA kernel 會非同步排程，計時邊界必須等待 GPU 完成。
        torch.cuda.synchronize()
        start = time.perf_counter()
        for _ in range(5):
            actual = x @ x
        torch.cuda.synchronize()
        result["matmul"][str(dtype)] = {
            "ms": (time.perf_counter() - start) * 200,
            "allclose": torch.allclose(actual.cpu().float(), expected, rtol=tolerance, atol=tolerance),
        }
        del actual, x
    result["peak_allocated_bytes"] = torch.cuda.max_memory_allocated()
    # 清除分配器快取，並另外檢查仍被張量持有的位元組數。
    torch.cuda.empty_cache()
    result["memory_released"] = torch.cuda.memory_allocated() == initial
    result["fp32_speedup"] = result["cpu_fp32_ms"] / result["matmul"]["torch.float32"]["ms"]
    result["status"] = "PASS" if result["memory_released"] and all(
        sample["allclose"] for sample in result["matmul"].values()
    ) else "FAIL"
    return result


if __name__ == "__main__":
    try:
        report = benchmark()
    except ImportError:
        report = {"status": "BLOCKED", "reason": "PyTorch is not installed in this environment"}
    except RuntimeError as error:
        report = {"status": "FAIL", "reason": str(error)}
    path = Path(__file__).resolve().parents[1] / "reports/pytorch_gpu_benchmark.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report["status"])
    sys.exit(0 if report["status"] == "PASS" else 2)
