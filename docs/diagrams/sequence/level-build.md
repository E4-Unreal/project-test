# 공간 레벨 조립 (시퀀스)

```mermaid
---
title: 공간 레벨 조립 (시퀀스)
---
sequenceDiagram
  participant R as lb.py
  participant K as lb_plan
  participant U as lb_build.py
  participant LB as ULevelBuilder
  participant OB as UOpeningBlueprintBuilder
  participant E as 엔진
  R->>K: 도면·설정 YAML
  K-->>R: 배치·묶음·동작
  R->>R: 블렌더 부품 FBX
  R->>K: 조립 명세 쓰기
  K-->>R: manifest.json
  R->>U: 에디터 Python 실행
  U->>E: 공용 재질 확인
  U->>LB: new_object·LoadManifest·Build
  LB->>E: 메시 임포트(공용 임포터)
  LB->>E: 건물 원본 레벨·PLA
  LB->>OB: 문·창 BP 만들기(명세의 Blueprints)
  OB-->>LB: BP 경로들
  LB->>E: 공간 레벨에 PLA·BP·조명 배치
  LB-->>U: 결과(수·경고)
  U->>E: 메인 맵(환경·LI)
  U-->>R: 결과 JSON
```
