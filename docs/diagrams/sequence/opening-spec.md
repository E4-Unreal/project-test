# 문·창 BP 만들기와 명세 전달 (시퀀스)

```mermaid
---
title: 문·창 BP 만들기와 명세 전달 (시퀀스)
---
sequenceDiagram
  participant OB as UOpeningBlueprintBuilder
  participant BP as 문 BP 기본값
  participant C as 구현체(기본 컴포넌트)
  OB->>BP: 부모 클래스로 BP 생성(있으면 불러와 기존 SCS 노드 정리)
  OB->>BP: 메시 컴포넌트 추가(Frame·LeafL·LeafR, 유리는 본체 아래)
  OB->>BP: OpeningComponentClass 추가
  OB->>BP: 컴파일
  OB->>BP: 생성 클래스 CDO·SCS 템플릿에서 구현체 찾기(부모 CDO 제외)
  OB->>C: ApplyOpeningSpec(Spec)
  C->>C: Spec 변수에 복사
  OB->>BP: 컴파일·저장(Spec 이 기본값으로 남음, 언로드·재로드 테스트로 확인)
```
