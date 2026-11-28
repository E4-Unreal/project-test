# 문·창 여닫이 테스트 시퀀스 (시퀀스)

```mermaid
---
title: 문·창 여닫이 테스트 시퀀스 (시퀀스)
---
sequenceDiagram
  participant R as TestRunner(커맨드릿·Tools 메뉴)
  participant G as 게임 프로세스
  participant S as 시퀀스 LS_Open_ID_사례
  participant D as OpeningDriver
  participant L as RuntimeLibrary
  participant O as 문 BP(구현체)
  R->>G: bench: -gauntlet + -ini 덮어쓰기(맵·시퀀스) / record: MRQ 명령행 렌더
  Note over S: 카메라 컷 둘: 여는 쪽 → 반대쪽
  G->>S: 재생
  S->>D: Spawnable 생성(템플릿 TargetTag, TargetPart: 사례의 부품, All 이면 비움)
  loop 매 틱
    D->>D: 대상 없으면 TargetTag 로 다시 찾기(3 s 넘으면 NO_TARGET 표지)
    S->>D: OpenAmount 키 값(0→1→0, 두 주기)
    alt TargetPart 비어 있음(All)
      D->>L: 값이 바뀌었으면 SetActorOpenAmount(문, 값, 즉시)
      L->>O: Execute_SetOpenAmount
    else 부품 하나
      D->>L: 값이 바뀌었으면 SetActorPartOpenAmount(문, 부품, 값, 즉시)
      L->>O: Execute_SetPartOpenAmount
    end
  end
  G-->>R: bench: CSV / record: MP4·PNG
  R->>R: 구간 FPS 집계·판정·JSON
```
