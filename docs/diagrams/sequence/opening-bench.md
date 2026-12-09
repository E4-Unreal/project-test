# 문·창 여닫이 테스트 시퀀스 (시퀀스)

```mermaid
---
title: 문·창 여닫이 테스트 시퀀스 (시퀀스)
---
sequenceDiagram
  participant P as lb.py record
  participant R as TestRunner(커맨드릿·Tools 메뉴)
  participant G as 게임 프로세스
  participant S as 시퀀스 LS_Open_ID_사례
  participant D as OpeningDriver
  participant L as RuntimeLibrary
  participant O as 문 BP(구현체)
  P->>R: -run=LevelBuilderTest -mode=record
  R->>G: bench: -gauntlet + -ini 덮어쓰기(맵·시퀀스) / record: MRQ 명령행 렌더(모든 카메라)
  Note over S: 카메라 둘 push·pull(끝까지 Spawn), 카메라 컷은 push 하나
  G->>S: 재생
  S->>D: Spawnable 생성(템플릿 TargetTag, TargetPart: 사례의 부품, All 이면 비움)
  loop 매 틱
    D->>D: 대상 없으면 TargetTag 로 다시 찾기(3 s 넘으면 NO_TARGET 표지)
    S->>D: OpenAmount 키 값(0→1→0, 한 주기)
    D->>D: 값 0 첫 틱 부품 기준 자세, 1·0 에 닿은 첫 틱 open·return 자세 사건(LEVELBUILDER_DRIVER_POSE)
    alt TargetPart 비어 있음(All)
      D->>L: 값이 바뀌었으면 SetActorOpenAmount(문, 값, 즉시)
      L->>O: Execute_SetOpenAmount
    else 부품 하나
      D->>L: 값이 바뀌었으면 SetActorPartOpenAmount(문, 부품, 값, 즉시)
      L->>O: Execute_SetPartOpenAmount
    end
  end
  G-->>R: bench: CSV(push 화면) / record: 카메라마다 MP4·PNG, 로그(자세 사건)
  R->>R: 구간 FPS 집계 / 면마다 움직임·전체 보임, 자세로 복귀·사례 부품만 열림·JSON
  R-->>P: levelbuilder_record.json(카메라별 영상)
  P->>P: 좌우 합성(왼쪽 push, 오른쪽 pull, 증분)
```
