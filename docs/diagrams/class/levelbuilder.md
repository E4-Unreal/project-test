# LevelBuilder 플러그인 (클래스)

```mermaid
---
title: LevelBuilder 플러그인 (클래스)
---
classDiagram
  namespace LevelBuilderEditor {
    class UOpeningBlueprintBuilder {
      +LoadDescs(Path) bool
      +Build() FLevelBuilderResult
    }
    class ULevelBuilder {
      +LoadManifest(Path) bool
      +Build() FLevelBuilderResult
    }
    class ULevelBuilderSettings
  }
  namespace LevelBuilderTestTools {
    class ALevelBuilderOpeningDriver {
      +float OpenAmount
      +FName TargetTag
      +FName TargetPart
    }
    class ALevelBuilderTestDoubleOpening
    class FOpeningContractTest
  }
  namespace LevelBuilderRuntime {
    class ILevelBuilderOpening {
      <<interface>>
      +ApplyOpeningSpec(Spec)
      +SetOpenAmount(Alpha, bInstant)
      +GetOpenAmount() float
      +SetPartOpenAmount(Part, Alpha, bInstant)
      +GetPartOpenAmount(Part) float
      +GetOpeningSpec() Spec
    }
    class FLevelBuilderOpeningSpec
    class ULevelBuilderOpeningComponent {
      +FLevelBuilderOpeningSpec Spec
      +Open()
      +Close()
    }
    class ULevelBuilderRuntimeLibrary {
      +FindOpening(Actor)
      +SetActorOpenAmount(Actor, Alpha, bInstant)
      +SetActorPartOpenAmount(Actor, Part, Alpha, bInstant)
      +FindPartComponent(Actor, Name)
      +EvaluateMotion(Motion, Closed, Alpha)
    }
  }
  ULevelBuilder --> UOpeningBlueprintBuilder : BP 만들기 맡김
  ULevelBuilder ..> ULevelBuilderSettings
  UOpeningBlueprintBuilder ..> ULevelBuilderSettings : 기본 클래스
  UOpeningBlueprintBuilder ..> ILevelBuilderOpening : 빌드 때 명세 전달
  ILevelBuilderOpening ..> FLevelBuilderOpeningSpec : 인자 타입
  ILevelBuilderOpening <|.. ULevelBuilderOpeningComponent : 기본 구현
  ULevelBuilderOpeningComponent *-- FLevelBuilderOpeningSpec : 저장
  ULevelBuilderRuntimeLibrary ..> ILevelBuilderOpening : 구현체 찾아 호출
  ALevelBuilderOpeningDriver ..> ULevelBuilderRuntimeLibrary : 값이 바뀐 틱에 SetActor(Part)OpenAmount
  ILevelBuilderOpening <|.. ALevelBuilderTestDoubleOpening : 테스트 대역
  FOpeningContractTest ..> ILevelBuilderOpening : 구현체 자동 찾기·검사
```
