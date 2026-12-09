# lb_bench 벤치 (클래스)

```mermaid
---
title: lb_bench 벤치 (클래스)
---
classDiagram
  class BenchConfig {
    +resolutions: tuple
    +variants: tuple
    +reference: str
    +tolerance_pct: float
    +segments: tuple
    +static_times: dict
    +static_lookup_pitch: float
    +rooms: dict
    +load(space_dir) BenchConfig
    +from_dicts(defaults, override) BenchConfig
    +with_overrides(variants, resolutions) BenchConfig
  }
  class Variant {
    +name: str
    +screen_percentage: int
    +ini: dict
    +cvars: dict
    +parse(name) Variant
  }
  class Segment {
    +name: str
    +duration: float
    +d_pitch: float
    +d_yaw: float
  }
  class RoomBench {
    +cameras: tuple
    +turn_eye: tuple
  }
  class CameraSpec {
    +name: str
    +room: str
    +eye: tuple
    +at: tuple
    +fov: float
  }
  class BenchPlan {
    +space_id: str
    +asset: str
    +map: str
    +rooms: dict
    +cameras: tuple
    +from_model(model, config) BenchPlan
    +to_json() dict
  }
  class PlanCamera {
    +label: str
    +room: str
    +kind: str
    +eye_ue: tuple
    +pitch: float
    +yaw: float
    +fov: float
  }
  class AptIni {
    +block(plan) str
    +strip(text) str
    +splice(text, block) str
  }
  class CsvProfile {
    +header: list
    +rows: list
    +parse(text) CsvProfile
    +summary() dict
    +segments(spans) dict
    +bins(span, step) list
  }
  class Quality {
    <<module quality>>
    +load_luma(path) ndarray
    +ssim(a, b) float
    +psnr(a, b) float
    +loss(ref, img) float
  }
  class BenchRunner {
    +plan: dict
    +plan_hash: str
    +run(res, variant, key) dict
    +collect(resolutions, variants, resume) dict
    +restore_ini() bool
    +ini_applied()
  }
  class BenchReport {
    +results: dict
    +build(tolerance) dict
    +sweet_spot(tolerance) dict
    +monotonic_warnings() list
    +graph(path)
    +compare_sheets(folder)
  }
  class Video {
    <<module video>>
    +pairs_from_report(report, videos_dir) list~Pair~
    +compose_all(pairs, videos_dir, force, jobs) dict
  }
  class Archive {
    <<module archive>>
    +select_files(results_dir, report) list
    +results_root(repo, override) Path
    +archive_run(results_dir, root, commit, force) dict
  }
  class Pair {
    +name: str
    +left: Path
    +right: Path
    +out: Path
  }
  class CameraBody {
    <<lb_plan.camera>>
    +radius: float
  }
  BenchConfig *-- Variant
  BenchConfig *-- Segment
  BenchConfig *-- RoomBench
  RoomBench *-- CameraSpec : 지정 카메라
  BenchPlan *-- PlanCamera
  BenchPlan ..> CameraSpec : 고정 카메라 고르기·회전 눈(방 가운데·turn_eye)
  BenchPlan ..> CameraBody : 여유 검사
  BenchRunner ..> BenchPlan : 계획 JSON
  BenchRunner ..> AptIni : ini 블록·복원
  BenchRunner ..> CsvProfile : 결과 해석
  BenchReport ..> Quality : 화질 지표
  Video ..> Pair : push 왼쪽·pull 오른쪽 합성
  Archive ..> Video : 합성 영상 이름(pairs_from_report)
```
