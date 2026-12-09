# LevelBuilderRuntime 상세 (클래스)

```mermaid
---
title: LevelBuilderRuntime 상세 (클래스)
---
classDiagram
  class ILevelBuilderOpening {
    <<interface>>
    +ApplyOpeningSpec(Spec)
    +GetOpeningSpec() FLevelBuilderOpeningSpec
    +SetOpenAmount(Alpha, bInstant)
    +GetOpenAmount() float
    +SetPartOpenAmount(Part, Alpha, bInstant)
    +GetPartOpenAmount(Part) float
  }
  class FLevelBuilderOpeningSpec {
    +int32 Version
    +FName Id
    +ELevelBuilderOpeningKind Kind
    +TArray~FLevelBuilderPartSpec~ Parts
  }
  class FLevelBuilderPartSpec {
    +FName ComponentName
    +ELevelBuilderPartRole Role
    +FLevelBuilderMotion Motion
  }
  class FLevelBuilderMotion {
    +ELevelBuilderMotionType Type
    +FVector Axis
    +float OpenAngleDeg
    +FVector OpenOffsetCm
    +Evaluate(Closed, Alpha) FTransform
  }
  class ULevelBuilderOpeningComponent {
    +FLevelBuilderOpeningSpec Spec
    +float OpenSpeed
    +ELevelBuilderOpenState State
    +FOnOpenStateChanged OnOpenStateChanged
    +Open()
    +Close()
    +Toggle()
    #BeginPlay()
    #TickComponent(Dt)
    -BuildPartStates()
    -ResolveParts()
    -MoveParts(Only, Alpha, bInstant)
    -ComputeState() ELevelBuilderOpenState
    -TArray~FPartState~ PartStates
  }
  class ULevelBuilderRuntimeLibrary {
    +FindOpening(Actor) UObject
    +SetActorOpenAmount(Actor, Alpha, bInstant) bool
    +GetActorOpenAmount(Actor) float
    +SetActorPartOpenAmount(Actor, Part, Alpha, bInstant) bool
    +GetActorPartOpenAmount(Actor, Part) float
    +FindPartComponent(Actor, Name) USceneComponent
    +EvaluateMotion(Motion, Closed, Alpha) FTransform
  }
  class ELevelBuilderMotionType {
    <<enumeration>>
    None
    Rotate
    Slide
  }
  class ELevelBuilderOpenState {
    <<enumeration>>
    Closed
    Opening
    Open
    Closing
  }
  ILevelBuilderOpening ..> FLevelBuilderOpeningSpec : 인자·반환
  FLevelBuilderOpeningSpec *-- FLevelBuilderPartSpec
  FLevelBuilderPartSpec *-- FLevelBuilderMotion
  FLevelBuilderMotion ..> ELevelBuilderMotionType
  ILevelBuilderOpening <|.. ULevelBuilderOpeningComponent
  ULevelBuilderOpeningComponent *-- FLevelBuilderOpeningSpec : 저장
  ULevelBuilderOpeningComponent ..> ELevelBuilderOpenState
  ULevelBuilderOpeningComponent ..> ULevelBuilderRuntimeLibrary : 부품 찾기·계산
  ULevelBuilderRuntimeLibrary ..> ILevelBuilderOpening : Execute_ 호출
```
