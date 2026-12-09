# TestTools 와 계약 검사 (클래스)

```mermaid
---
title: TestTools 와 계약 검사 (클래스)
---
classDiagram
  class ALevelBuilderOpeningDriver {
    <<TestTools>>
    +float OpenAmount
    +FName TargetTag
    +FName TargetPart
    +float FindTimeoutSeconds
    #BeginPlay()
    #Tick(Dt)
    -TArray~TWeakObjectPtr~ Targets
    -float LastSent
  }
  class FOpeningContractTest {
    <<TestTools>>
    +GetTests(Names, Commands)
    +RunTest(ClassPath) bool
    -FindImplementers() TArray
    -CheckClassContract(Class) bool
    -CheckBuiltBlueprint(Class) bool
  }
  class ALevelBuilderTestDoubleOpening {
    <<TestTools>>
    +LastSpec
    +LastAlpha
    +LastPart
    +LastPartAlpha
  }
  class ILevelBuilderOpening {
    <<interface>>
  }
  ALevelBuilderOpeningDriver ..> ILevelBuilderOpening : SetActorOpenAmount 또는 SetActorPartOpenAmount
  FOpeningContractTest ..> ILevelBuilderOpening : 구현체 자동 찾기·검사
  ILevelBuilderOpening <|.. ALevelBuilderTestDoubleOpening
```
