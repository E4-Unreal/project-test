# 공간 하나 벤치 실행 (시퀀스)

```mermaid
---
title: 공간 하나 벤치 실행 (시퀀스)
---
sequenceDiagram
  actor U as 사용자
  participant R as run_space.py
  participant K as benchkit
  participant E as 에디터 Python
  participant G as 게임(창 없음)
  participant A as AutomatedPerfTesting
  U->>R: id bench
  R->>K: BenchConfig.load
  K->>K: BenchPlan.from_model
  K->>K: 카메라 여유 검사
  R->>E: 계획 JSON
  E->>E: 시퀀스·벤치 맵·카메라
  R->>K: 지난 백업 있으면 ini 복원
  R->>K: AptIni 공간 블록(원문 백업)
  loop 해상도 × 배율
    R->>G: ResX·ResY·배율
    G->>A: 시퀀스 테스트
    A-->>G: CSV(구간 FPS)
    G->>A: 고정 카메라 테스트
    A-->>G: CSV·스크린샷
    G-->>R: 종료
    R->>K: CsvProfile 해석·판마다 저장
  end
  R->>K: ini 되돌림(백업)
  R->>K: BenchReport
  K-->>U: 그래프·비교 이미지·가성비 지점
```
