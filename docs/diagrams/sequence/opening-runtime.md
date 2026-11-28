# 문 열기 — 인터페이스로 (시퀀스)

```mermaid
---
title: 문 열기 — 인터페이스로 (시퀀스)
---
sequenceDiagram
  participant T as 게임·테스트·검사·벤치
  participant L as RuntimeLibrary
  participant C as 구현체(기본 컴포넌트)
  participant M as LeafL·LeafR 메시
  C->>M: BeginPlay: 이름으로 찾고 닫힌 변환 기억
  T->>L: SetActorOpenAmount(문 액터, 1, 즉시?)
  L->>L: FindOpening(액터·컴포넌트)
  L->>C: Execute_SetOpenAmount(1, bInstant)
  alt 즉시
    C->>M: 열린 자세로 바로
  else 보간
    loop 매 틱
      C->>M: SetRelativeTransform(EvaluateMotion)
    end
  end
  T->>L: GetOpenAmount 로 확인
```
