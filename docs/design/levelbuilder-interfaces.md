# LevelBuilder 인터페이스 설계

## 입력

- 계획: 렌더 설정 확정 + LevelBuilder 플러그인(2026-11-28 승인, 인계 파일 `test-levelbuilder-20261128-225601.md`)
- 규칙 명세: 없음. 계약은 `Test/Plugins/LevelBuilder/Source/LevelBuilderRuntime/Public/LevelBuilderOpeningContract.h` 의 주석과
  계약 검사(`LevelBuilder.Contract.*`)가 대신한다.
- 작업: 계획의 커밋 단위. T3 런타임·TestTools, T4 에디터 빌더, T7 여닫이 구동 액터, T8 테스트 실행기, T9 부품별 여닫기,
  T10 구동 액터 자세 사건, T11 실행기 자세 판정.

## 결정

| 타입 | 종류 | 모듈 | 이유 | 구현체 수 | 대상 작업 | 규칙 ID |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| ILevelBuilderOpening | 인터페이스 | LevelBuilderRuntime | 부모가 게임마다 다른 문·창 클래스가 같은 계약을 따라야 하고, 플러그인 자체 테스트는 게임 구현을 모르고 이 계약으로만 연다. 블루프린트 구현도 받는다. 구현체: 내장 컴포넌트, 테스트 대역, 게임 구현 | 3 | T3 | - |
| FLevelBuilderOpeningSpec | 구조체 | LevelBuilderRuntime | 인터페이스 인자 타입이라 계약의 일부. 값으로 비교·저장하고 BP 기본값에 남는다 | - | T3 | - |
| FLevelBuilderPartSpec | 구조체 | LevelBuilderRuntime | 명세의 부품 하나(이름으로 컴포넌트를 찾는다) | - | T3 | - |
| FLevelBuilderMotion | 구조체 | LevelBuilderRuntime | 열림 동작 계산은 결정적이라 Actor 밖 순수 계산(Evaluate)으로 두고 월드 없이 테스트한다 | - | T3 | - |
| ULevelBuilderRuntimeLibrary | UObject | LevelBuilderRuntime | 상태 없는 도우미(함수 라이브러리). 액터만 알면 구현체를 찾아 Execute_ 로 부른다(Python·시퀀서·테스트) | - | T3 | - |
| ULevelBuilderOpeningComponent | 컴포넌트 | LevelBuilderRuntime | 계약의 기본 구현. 부모 클래스를 바꾸지 않고 어떤 액터에도 붙인다(사용자 결정: 내장 액터 클래스 대신 컴포넌트) | - | T3 | - |
| ALevelBuilderTestDoubleOpening | 액터 | LevelBuilderTestTools | 테스트 대역: 액터가 직접 구현한 경우. UCLASS 라 `#if WITH_DEV_AUTOMATION_TESTS` 로 감쌀 수 없어 DeveloperTool 모듈에 둔다(출시 빌드 제외) | - | T3 | - |
| FLevelBuilderTestWorld | 구조체 | LevelBuilderTestTools | 맵 없는 테스트 게임 월드(BeginPlay·틱). 런타임·에디터·계약 테스트가 함께 쓴다 | - | T3 | - |
| ALevelBuilderOpeningDriver | 액터 | LevelBuilderTestTools | 여닫이 테스트 시퀀스 구동(시퀀서가 OpenAmount 키, 태그로 찾은 대상에 계약으로 전달). 테스트 전용이라 DeveloperTool, 시퀀스 Spawnable | - | T7 | - |
| FLevelBuilderDriverPoseEvent | 구조체 | LevelBuilderTestTools | 구동 액터가 남기는 부품 자세 사건(open·return·missing, 기준 대비 cm·도). 값으로 테스트에서 조회하고 같은 내용을 로그 표지로 남긴다 | - | T10 | - |
| UOpeningBlueprintBuilder | UObject | LevelBuilderEditor | 상태를 가진 빌더(빌드 한 번에 객체 하나). 단계는 protected virtual 이라 게임이 상속해 바꾼다. 나중의 에디터 화면이 만들어 부르도록 Blueprintable | - | T4 | - |
| ULevelBuilder | UObject | LevelBuilderEditor | 레벨 빌더(임포트 → 건물 원본 레벨 → PLA → 문·창 BP → 공간 레벨). 문·창은 UOpeningBlueprintBuilder 에 맡긴다 | - | T4 | - |
| ULevelBuilderSettings | UObject | LevelBuilderEditor | 프로젝트 설정(UDeveloperSettings): 문·창 부모 클래스와 구현 컴포넌트 기본값 | - | T4 | - |
| FLevelBuilderManifest | 구조체 | LevelBuilderEditor | 조립 명세(JSON). 값으로 읽고 검증한다. 런타임 로딩 때 런타임 모듈로 옮길 수 있게 엔진 타입만 쓴다 | - | T4 | - |
| FLevelBuilderMeshDesc | 구조체 | LevelBuilderEditor | 명세의 메시(FBX 또는 기존 에셋, Nanite·충돌·재질 칸) | - | T4 | - |
| FOpeningPartDesc | 구조체 | LevelBuilderEditor | 문·창 BP 의 부품 메시 컴포넌트 | - | T4 | - |
| FOpeningBlueprintDesc | 구조체 | LevelBuilderEditor | 문·창 BP 설명(부모·컴포넌트 클래스, 명세, 부품) | - | T4 | - |
| FLevelBuilderPlacement | 구조체 | LevelBuilderEditor | 레벨에 놓는 메시·조명 하나(Packed·Loose) | - | T4 | - |
| FLevelBuilderOpeningPlacement | 구조체 | LevelBuilderEditor | 문·창 BP 를 놓는 자리 | - | T4 | - |
| FLevelBuilderResult | 구조체 | LevelBuilderEditor | 빌드 결과(성공, 단계별 수, 경고·오류 문구). Python 이 그대로 읽는다 | - | T4 | - |
| FLevelBuilderMeshImporter | 구조체 | LevelBuilderEditor | 두 빌더가 함께 쓰는 메시 임포터(내부용, Private). 상태 없는 정적 함수 묶음 | - | T4 | - |
| FLevelBuilderRootGuard | 구조체 | LevelBuilderEditor | 빌드 동안 빌더 객체를 GC 에서 지키는 범위 객체(내부용, Private). 맵을 새로 열 때 도는 GC 대비 | - | T4 | - |
| ULevelBuilderTestRunner | UObject | LevelBuilderEditor | 벤치·녹화 실행기(상태: 마지막 보고서·취소). 커맨드릿과 Tools 메뉴가 같은 객체를 부른다. 프로세스 실행은 protected virtual(LaunchGame) | - | T8 | - |
| FLevelBuilderTestOptions | 구조체 | LevelBuilderEditor | 실행기 옵션(맵·시퀀스·필터·해상도·출력·계획·시간 제한) | - | T8 | - |
| ULevelBuilderTestCommandlet | UObject | LevelBuilderEditor | 헤드리스 진입점(-run=LevelBuilderTest), 종료 코드 0·1·2 | - | T8 | - |
| FMarker | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 시퀀스 구간 마커 | - | T8 | - |
| FSegment | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 마커 구간 [i, i+1) | - | T8 | - |
| FSegmentStats | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 구간별 FPS·GPU 시간 | - | T8 | - |
| FPoseEvent | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 녹화 로그에서 읽은 구동 액터 자세 사건 한 줄 | - | T11 | - |
| FPoseTolerance | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 자세 판정 허용치(주기 수, 복귀 cm·도, 열림 최소 cm·도). 계획 JSON 값 | - | T11 | - |
| FPartPoseMax | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 부품별 열림·복귀 최대 차이(결과 JSON) | - | T11 | - |
| FPoseJudgement | 구조체 | LevelBuilderEditor | 실행기 순수 로직(내부용, Private): 자세 판정 결과(통과·이유·부품별 최대·주기 수) | - | T11 | - |

## 대안 비교

계약은 여러 모듈·게임이 기대는 큰 경계라 두 안을 비교했다(계획 대화, 2026-11-28).

| 안 | 제약 | 모양(타입·함수) | 테스트 쉬움 | 바꾸기 쉬움 | 비용 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| A | 내장 액터 클래스(ALevelBuilderDoor·Window)를 부모로 | 액터 상속, 열기 함수는 액터 멤버 | 게임 구현을 플러그인이 알아야 함 | 게임마다 부모가 정해져 있어 못 씀 | 낮음 |
| B | 인터페이스 하나 + 기본 구현은 컴포넌트 | ILevelBuilderOpening(Apply·Get·Set·GetOpenAmount), 컴포넌트·액터 어느 쪽이든 구현 | 계약 검사가 구현을 몰라도 됨(대역·게임 구현 동일 경로) | 부모 클래스를 설정으로 바꿈 | 중간 |

- 추천: B. 게임마다 부모 클래스가 정해질 수 있고(사용자 요청), 플러그인 자체 테스트는 게임 함수를 알 수 없다.
- 사용자 결정: B(2026-11-28, "이 플러그인은 그거와 독립적이었으면", "인터페이스로 진행해야 하는 거 아니야?", "컴포넌트로 해도 되지 않나").

## 변경 이력

- 2026-11-28 처음 작성: T3(런타임 계약·기본 컴포넌트·TestTools 대역)
- 2026-11-28 T4: 에디터 모듈(명세·설정·BP 빌더·레벨 빌더)
- 2026-11-29 T7: 여닫이 구동 액터
- 2026-11-29 T8: 테스트 실행기(bench·record, 커맨드릿, Tools 메뉴)
- 2026-11-29 T9: 부품별 여닫기. ILevelBuilderOpening 에 SetPartOpenAmount·GetPartOpenAmount(BlueprintNativeEvent) 추가,
  기본 컴포넌트·대역이 움직이는 부품마다 열린 정도를 둔다. 도우미 SetActorPartOpenAmount·GetActorPartOpenAmount,
  구동 액터 TargetPart. 새 타입은 없다(기존 행 그대로).
- 2026-11-29 T10: 구동 액터 자세 사건(FLevelBuilderDriverPoseEvent, 로그 표지 LEVELBUILDER_DRIVER_POSE, GetPoseEvents).
  제자리 복귀를 화소가 아니라 부품 자세로 판정하려고(PC·품질 설정과 무관) 구동 액터가 0·1 에 닿은 틱의 상대 변환을 기준과 비교한다.
- 2026-11-29 T11: 실행기 자세 판정(ParseDriverPoseLines·JudgePoses, FPoseEvent·FPoseTolerance·FPartPoseMax·FPoseJudgement).
  녹화 로그의 구동 액터 자세 사건으로 제자리 복귀·사례 부품만 열림을 판정하고, 화소 복귀는 참고값으로만 남긴다.
