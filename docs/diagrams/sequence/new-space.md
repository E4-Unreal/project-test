# 새 공간 하나를 옮기는 순서 (역할별)

```mermaid
---
title: 새 공간 하나를 옮기는 순서 (역할별)
---
sequenceDiagram
  actor U as 사용자
  participant C as Claude
  participant S as 스크립트
  U->>C: 실측 W×D×H·사진
  C->>C: survey 기록(값 그대로)
  C->>C: floorplan·scene·expect 작성
  rect rgb(230,230,230)
  C->>C: 창호 spec 작성(다음 계획)
  end
  C->>S: run_space id all
  S->>S: 모델링·레벨·검사·촬영
  S-->>C: 결과 JSON·사진
  C->>C: 사진과 대조·도면 수정
  C-->>U: 결과 사진·가정값 목록
  U->>C: 추가 실측·사진(가정값 해소)
```
