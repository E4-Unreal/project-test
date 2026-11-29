# LevelBuilder

모델링 파일(FBX)과 배치 명세(JSON)를 받아, 고정 건물은 Packed Level Actor 로 묶고 문·창은 여닫는 블루프린트 액터로 만든 뒤
둘을 조립한 레벨(Level Instance 로 쓰는 맵)을 만드는 언리얼 플러그인이다. 공간 파이프라인(`levelbuilder/`)이 쓰지만
공간 이름·게임 코드에 기대지 않는다.

## 모듈

| 모듈 | 종류 | 맡는 일 |
|---|---|---|
| `LevelBuilderRuntime` | Runtime | 문·창 계약(`ILevelBuilderOpening`, 명세 구조체, 동작 계산), 구현체 찾기·호출 도우미(`ULevelBuilderRuntimeLibrary`), 기본 구현 컴포넌트(`ULevelBuilderOpeningComponent`) |
| `LevelBuilderEditor` | Editor | 조립 명세 읽기·검증, 메시 임포터, 문·창 BP 빌더(`UOpeningBlueprintBuilder`), 레벨 빌더(`ULevelBuilder`), 프로젝트 설정 |
| `LevelBuilderTestTools` | DeveloperTool | 테스트 전용: 테스트 월드, 테스트 대역(`ALevelBuilderTestDoubleOpening`), 계약 검사. 개발 빌드·`-game` 실행에는 들어가고 Shipping 에서는 빠진다 |

의존은 Editor·TestTools → Runtime 한 방향이다. 게임이 보는 헤더는 `LevelBuilderOpeningContract.h` 하나다.

## 문·창 계약

```cpp
// LevelBuilderOpeningContract.h
UINTERFACE(MinimalAPI, Blueprintable) class ULevelBuilderOpening : public UInterface { ... };
class ILevelBuilderOpening
{
    void ApplyOpeningSpec(const FLevelBuilderOpeningSpec& Spec);   // 빌드 때 BP 기본값에서 한 번. 구현체가 저장한다
    FLevelBuilderOpeningSpec GetOpeningSpec() const;               // 저장한 명세
    void SetOpenAmount(float Alpha, bool bInstant);                // 모든 움직이는 부품을 같은 값으로. 0 닫힘 ~ 1 열림, 범위 밖은 잘라 쓴다
    float GetOpenAmount() const;                                   // 움직이는 부품 열린 정도의 최댓값
    void SetPartOpenAmount(FName ComponentName, float Alpha, bool bInstant);  // 그 부품만(다른 부품은 그대로)
    float GetPartOpenAmount(FName ComponentName) const;
};
```

- 모두 BlueprintNativeEvent 다. 부르는 쪽은 `ILevelBuilderOpening::Execute_SetOpenAmount(Obj, …)` 를 쓰거나, 액터만 알면
  `ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, Alpha, bInstant)` 를 쓴다(액터 자신 또는 구현한 첫 컴포넌트를 찾는다,
  에디터 월드에서도 블루프린트 구현이 실행된다). Python: `unreal.LevelBuilderRuntimeLibrary.set_actor_open_amount(actor, 1.0, True)`.
- 실패 방식: 명세의 부품 컴포넌트를 찾지 못하면 경고 로그(`part component '<이름>' not found, skipped`)만 남기고 건너뛴다.
- 부품별 여닫기(2026-11-29 추가. 명세 `Version` 은 그대로 1, 게임 구현은 두 함수를 더 구현해야 한다):
  - 열린 정도는 움직이는 부품(`Motion.Type` 이 `None` 아닌 것)마다 따로 있고, 명세를 받는 순간부터 0 으로 있다.
    저장된 BP 를 스폰한 직후·에디터 월드에서 Set 전에 불러도 `GetPartOpenAmount` 는 0 이다.
  - 명세에 없는 이름: `SetPartOpenAmount` 는 경고 후 무시, `GetPartOpenAmount` 는 -1.
  - 움직이지 않는 부품(Frame·Glass): `SetPartOpenAmount` 는 경고 후 무시, `GetPartOpenAmount` 는 0.
  - 도우미: `SetActorPartOpenAmount(Actor, Part, Alpha, bInstant)`·`GetActorPartOpenAmount(Actor, Part)`(구현체가 없으면 false·-1).
  - 기본 컴포넌트의 전체 상태: Target > Current 인 부품이 있으면 Opening, 아니고 Target < Current 인 부품이 있으면 Closing,
    모두 도달했으면 최댓값 > 0 이면 Open, 아니면 Closed. `Toggle()` 은 Open·Opening 이면 전체 닫기, 아니면 전체 열기.
- 동작(`FLevelBuilderMotion`): `Rotate` 는 부품 로컬 축(원점 = 경첩)으로 `닫힌 회전 * FQuat(Axis, OpenAngleDeg × Alpha)`,
  `Slide` 는 부품 로컬 방향 `OpenOffsetCm × Alpha` 이동이다. FRotator yaw +θ 는 `Axis (0,0,1)`·`+θ`, roll +θ 는 `Axis (1,0,0)`·`−θ`.
- 명세에는 `Version` 이 있다. 개발 단계라 `Version` 은 1 로 고정하고, 바뀐 내용은 아래 "계약 변경 기록"에 날짜와 함께 적는다. `Id` 는 BP 유형 이름(BlueprintName)이고, 개구부 하나하나는 액터 태그로 가른다.

### 계약 변경 기록

개발 단계라 명세 `Version` 은 1 로 고정하고, 바뀐 내용만 여기 날짜와 함께 적는다.

- 2026-11-29: 부품별 여닫기(`SetPartOpenAmount`·`GetPartOpenAmount`) 추가.
- 2026-11-29: 부품 역할 `Leaf`·`Sash` 를 `Panel` 하나로 합침(`Frame`·`Panel`·`Glass`). 부품 이름은 IFC 위치다:
  문짝은 열리는 쪽(문 로컬 +Y)을 보고 `Left`·`Right`(+ 유리 `Left_Glass`), 창짝은 실내에서 바깥을 본 칸 위치
  (`Bottom`·`Top_Right` …, 행은 아래부터 `Bottom·Middle·Top`, 열은 `Left·Middle·Right`).

### 게임 쪽 구현 두 가지

부모 클래스는 게임마다 정해질 수 있으므로(설정으로 바꾼다), 계약은 액터든 컴포넌트든 구현하면 된다.

1. **컴포넌트 방식(기본)**: 문·창 BP 에 `ULevelBuilderOpeningComponent` 를 붙인다(빌더가 설정대로 붙인다).
   게임은 `Open()`·`Close()`·`Toggle()` 이나 `OnOpenStateChanged` 를 쓴다. 입력·상호작용 트리거는 게임이 만든다.
   자기 컴포넌트를 쓰려면 `UActorComponent` 를 상속해 계약을 구현하고 설정 `OpeningComponentClass` 로 지정한다.
2. **액터 방식**: 게임의 문 부모 클래스가 계약을 직접 구현한다. 설정 `DoorParentClass`·`WindowParentClass` 를 그 클래스로,
   `OpeningComponentClass` 는 비운다. 빌더는 생성 BP 의 CDO 에 명세를 넘긴다.

   ```cpp
   UCLASS() class AMyDoor : public AActor, public ILevelBuilderOpening
   {
       GENERATED_BODY()
       UPROPERTY() FLevelBuilderOpeningSpec Spec;   // 저장해야 BP 컴파일·저장 뒤에도 남는다
       virtual void ApplyOpeningSpec_Implementation(const FLevelBuilderOpeningSpec& In) override { Spec = In; }
       virtual FLevelBuilderOpeningSpec GetOpeningSpec_Implementation() const override { return Spec; }
       virtual void SetOpenAmount_Implementation(float Alpha, bool bInstant) override;   // Spec.Parts 의 Motion.Evaluate 로 부품을 옮긴다
       virtual float GetOpenAmount_Implementation() const override;                       // 움직이는 부품의 최댓값
       virtual void SetPartOpenAmount_Implementation(FName Part, float Alpha, bool bInstant) override;
       virtual float GetPartOpenAmount_Implementation(FName Part) const override;
   };
   ```

구현이 맞는지는 계약 검사가 본다: `LevelBuilder.Contract.<클래스>` 가 메모리의 C++ 구현 클래스와 그 계층의 BP, 계약을 직접 더한 BP 를
자동으로 찾아 열기·닫기·범위 자르기·보간(10 s 안)·없는 부품 건너뛰기와 부품별 여닫기(Set 전 0, 모르는 부품 -1, 고정 부품 0,
한 부품만 열기, 부품별 보간, 전체 값은 최댓값)를 확인한다. `LevelBuilder.ContractBuilt.<BP>` 는 빌더가 만든
BP(`/Game/Spaces/**/Blueprints/`)가 저장된 명세대로 열리고 닫히는지, 스폰 직후 부품 값이 0 인지, 움직이는 부품이 둘 이상이면
한 부품만 열었을 때 나머지가 닫힌 자세 그대로인지 본다(구현체가 없는 BP, 예: PLA 는 대상 아님으로 건너뜀).

## 설정

프로젝트 설정 > Plugins > Level Builder(`DefaultEditor.ini` `[/Script/LevelBuilderEditor.LevelBuilderSettings]`).

| 키 | 기본값 | 뜻 |
|---|---|---|
| `DoorParentClass` | `Actor` | 문 BP 부모 |
| `WindowParentClass` | `Actor` | 창 BP 부모 |
| `OpeningComponentClass` | `LevelBuilderOpeningComponent` | 붙일 계약 구현 컴포넌트. 비우면 붙이지 않는다 |

우선순위는 명세의 BP 설명(`ParentClass`·`ComponentClass`) → 이 설정이다.

## 조립 명세(JSON)

`FLevelBuilderManifest` 를 `FJsonObjectConverter` 로 읽는다(키는 필드 이름, 대소문자 무시). `SchemaVersion` 이 다르면 거부한다.
아래 값은 형식을 보이는 예시다(dt-space 실제 명세는 `build/dt-space/results/level_manifest.json`).
로드 전에 검증한다: `Root` 는 `/Game/` 아래 올바른 패키지 경로이고 `..` 가 없어야 하며, 이름 유일, 부품·배치가 가리키는 메시·BP 가
있어야 하고, 부모 부품은 앞에 와야 한다.

```json
{
 "SchemaVersion": 1,
 "Root": "/Game/Spaces/DtSpace",
 "AssetName": "DtSpace",
 "Meshes": [
  {"Name": "SM_DtSpace_Wall_W1", "File": "C:/…/fbx/SM_DtSpace_Wall_W1.fbx", "Asset": "", "Nanite": true,
   "Collision": "complex", "Materials": {"Paint_Wall": "/Game/Spaces/Shared/Materials/MI_Space_Paint_Wall.MI_Space_Paint_Wall"}}
 ],
 "Blueprints": [
  {"BlueprintName": "BP_DtSpace_Door_160x210_76e046", "Kind": "Door", "ParentClass": "", "ComponentClass": "",
   "Spec": {"Version": 1, "Id": "BP_DtSpace_Door_160x210_76e046", "Kind": "Door",
            "Parts": [{"ComponentName": "Left", "Role": "Panel",
                       "Motion": {"Type": "Rotate", "Axis": {"X": 0, "Y": 0, "Z": 1}, "OpenAngleDeg": -90}}]},
   "Parts": [{"Name": "Frame", "Mesh": "SM_…_Frame", "Parent": "", "Location": {"X": 0, "Y": 0, "Z": 0},
              "Rotation": {"Pitch": 0, "Yaw": 0, "Roll": 0}, "Movable": false},
             {"Name": "Left_Glass", "Mesh": "SM_…_Glass", "Parent": "Left", "Movable": true}]}
 ],
 "BuildingLabel": "BPP_DtSpace_Building", "BuildingFolder": "Structure", "BuildingTags": ["Space:dt-space"],
 "Packed": [{"Label": "Wall_W1", "Mesh": "SM_DtSpace_Wall_W1", "Location": {"X": -10, "Y": 10, "Z": 0},
             "Rotation": {"Pitch": 0, "Yaw": 0, "Roll": 0}, "Folder": "Structure/Walls", "Tags": [], "Mobility": "Static"}],
 "Loose": [{"Label": "RectLight_R01_01", "Light": "rect", "LightLumens": 3000, "LightWidthCm": 116, "LightHeightCm": 26,
            "Location": {"X": 157.5, "Y": -846, "Z": 274.5}, "Rotation": {"Pitch": -90, "Yaw": 0, "Roll": 0},
            "Mobility": "Movable", "Folder": "R01_MonitoringRoom/Lighting", "Tags": ["Space.Group:ceiling_devices"]}],
 "Openings": [{"Id": "D1", "Label": "Door_D1", "BlueprintName": "BP_DtSpace_Door_160x210_76e046",
               "Location": {"X": 65, "Y": -701.5, "Z": 0}, "Rotation": {"Pitch": 0, "Yaw": 0, "Roll": 0},
               "Folder": "R02_TestLab/Doors/D1", "Tags": ["Space.Elem:D1"]}]
}
```

- 메시는 FBX(`File`)를 자동 임포트하거나 이미 있는 에셋(`Asset`)을 쓴다. 임포트한 메시만 Nanite·충돌(`complex|box|none`)·
  재질 칸을 바꾸고, 임포트가 함께 만든 재질·텍스처는 지운다. 증분 임포트는 없다(부르는 쪽이 `Root` 를 비운다).
- `Packed` 는 원본 레벨 → PLA 로 묶고, ISM 인스턴스 총수가 `Packed` 수와 같아야 성공이다.
- 문·창만 양산할 때는 `Root`·`Meshes`·`Blueprints` 만 있는 JSON 을 `UOpeningBlueprintBuilder` 에 준다.

## 쓰는 법

```python
# 레벨 전체(출력: Root/Meshes, LevelInstances/LI_<Asset>_{Building,Space}, Blueprints/{BPP_<Asset>_Building, BP_*})
b = unreal.new_object(unreal.LevelBuilder); b.load_manifest(path); r = b.build()   # r.success, r.counts, r.messages
# 문·창 BP 만(같은 이름이 있으면 갱신, 한 번의 빌드 안에서 같은 이름에 다른 내용이면 오류)
o = unreal.new_object(unreal.OpeningBlueprintBuilder); o.load_descs(path); o.build()
```

- 두 빌더는 상태를 가진 UObject(빌드 한 번에 객체 하나)이고 단계 함수는 `protected virtual` 이라 상속해 바꿀 수 있다.
  나중의 에디터 화면(Editor Utility Widget)이 같은 객체를 만들어 부르면 된다.
- BP 갱신 순서: 기존 SCS 노드 정리 → 부품 추가 → 컴파일 → 명세 전달(생성 클래스 CDO·네이티브 기본 컴포넌트·SCS 템플릿, 부모 CDO 에는
  쓰지 않음) → 컴파일·저장. 구현체가 0개면 실패, 둘 이상이면 모두에게 넘기고 경고한다.
- 출시 뒤 사용자 파일로 맵을 만드는 런타임 로딩은 아직 없다. 하게 되면 명세 구조체를 런타임 모듈로 옮기고 JSON 형식은 그대로 쓴다.

## 벤치·녹화 실행기

`ULevelBuilderTestRunner`(에디터 모듈)가 벤치 시퀀스를 늘 별도 게임 프로세스(`-game -RenderOffscreen`)에서 돌린다. 에디터 창(PIE)
안에서 재면 FPS 가 왜곡되기 때문이다. 커맨드릿과 에디터 메뉴가 같은 실행기를 부르므로 결과가 같다.

```bash
UnrealEditor-Cmd <uproject> -run=LevelBuilderTest -mode=bench|record|all -map=/Game/Spaces/<Asset>/Bench/L_<Asset>_Bench \
  -plan=<bench_plan.json> -out=<폴더> [-sequences=<경로,…>] [-filter=Turn|Open] [-resx=1920 -resy=1080 -fps=30 -timeout=900]
```

- 에디터: Tools > Level Builder > Run Bench / Run Record / Run All. 지금 열린 `/Game/Spaces/<Asset>/…` 맵의 벤치 맵,
  `Saved/LevelBuilder/<Asset>/bench_plan.json`(공간 파이프라인 `bench` 가 둔 사본), 출력 `Saved/LevelBuilder/<Asset>/` 를 쓴다.
  진행은 알림 창(취소 가능), 결과는 메시지 로그 `LevelBuilder`.
- 시퀀스: `-sequences` 가 없으면 맵 폴더의 `LS_*_Bench_*` 전부. `_Bench_Open_<ID>` 는 여닫이, 나머지는 회전 시퀀스다.
  구간은 시퀀스의 표시 마커 `[마커 i, 마커 i+1)`, 마지막은 시퀀스 끝까지이고 `warmup` 은 통계에서 뺀다.
- bench: 시퀀스마다 AutomatedPerfTesting(`-gauntlet=AutomatedSequencePerfTest`)을 띄우고 CSV 를 구간별 FPS·GPU 시간으로 낸다.
  맵·시퀀스는 `-ini:Engine:[/Script/AutomatedPerfTesting.AutomatedSequencePerfTestProjectSettings]:MapsAndSequencesToTest=(…)`
  명령행 덮어쓰기로 주므로 `DefaultEngine.ini` 를 바꾸지 않는다(2026-11-29 실측으로 등록 확인). 구동 액터가 대상을 못 찾으면
  (`LEVELBUILDER_DRIVER_NO_TARGET`) 판정 실패다.
- record: Movie Render Queue 명령행 렌더(`-LevelSequence -MoviePipelineConfig -MoviePipelineLocalExecutorClass=…InProcessExecutor`).
  프리셋 `<맵 폴더>/MRQ_LevelBuilderRecord` 는 실행기가 만든다(30 fps, 해상도, 카메라 설정 `bRenderAllCameras`, Deferred 패스, PNG,
  MP4 `MoviePipelineMP4EncoderOutput`, 파일 이름 `{sequence_name}/{camera_name}/{sequence_name}.{frame_number}`). 카메라 폴더는
  여닫이가 정확히 `push`·`pull` 둘(시퀀스 카메라 바인딩 이름), 회전이 하나여야 하고, 카메라마다 PNG 수·MP4 하나를 본다.
  MP4 는 여닫이 `videos/cameras/open_<ID>_<사례>_<카메라>.mp4`, 회전 `videos/<방>_turn.mp4` 로 옮기고, 대표 프레임만
  `keep/<시퀀스>/<카메라>.<구간>.png` 에 남긴 뒤 PNG 를 지운다.
  - 좌우 합성(왼쪽 `push`, 오른쪽 `pull` → `videos/open_<ID>_<사례>.mp4`)은 공간 파이프라인 `lb.py <id> record` 가 커맨드릿 뒤에 한다.
    에디터 Tools 메뉴 녹화는 합성을 부르지 않아 카메라별 영상까지만 나온다.
- 판정:
  - 화면(대표 프레임, 0~255): 여닫이는 면(카메라)마다 max(닫힘 대 여는 중, 닫힘 대 열림) 평균 차이(계획의 판정 상자 안) > 10 이면
    움직임, 계획의 `full` 이고 투영 상자가 화면 안이면 전체 보임. 모든 대표 프레임의 색 점(분홍 R>G+60·B>G+40, 초록 G>R+60·G>B+60)이 0.
  - 부품 자세(녹화 로그 `LEVELBUILDER_DRIVER_POSE`, 계획 `pose_*`): 매 주기 움직이는 부품 전체(`cases.All.parts`)가 기준 대비
    ≤ 0.1 cm·0.1° 로 돌아오면 제자리 복귀, 열림 때 사례 부품이 ≥ 1 cm 또는 ≥ 1° 이고 나머지가 ≤ 0.1 cm·0.1° 면 사례 부품만 열림.
    사건 없음·주기 부족·부품 사건 누락·`missing` 은 실패. 결과 `pose`(통과·이유·부품별 최대 차). `-plan` 없이 녹화하면
    "no plan: pose unknown" 으로 실패다(전체 보임과 같은 규칙).
  - 대상 찾음: 녹화 로그에 `LEVELBUILDER_DRIVER_NO_TARGET` 이 없어야 한다(bench 와 같음).
  - 닫힘 대 끝 닫힘 화소 차이는 `returned_pixels` 참고값으로만 남긴다. Lumen 밝기가 닫힌 뒤 덜 가라앉아 화면 전체가 고르게 밝아지는
    차이라 품질 설정·스트리밍·GPU 에 따라 PC 마다 갈린다(2026-11-29 문 사례 3건 2.56~2.82 > 2). PC 와 무관한 자세 값으로 판정한다.
- 공간 파이프라인 `lb.py <id> record` 는 커맨드릿 뒤 이번 실행 결과를 본 checkout `Test/Saved/LevelBuilder/<Asset>/Runs/<시각>_<커밋>/` 에
  보관한다(Tools 메뉴 출력 `Saved/LevelBuilder/<Asset>/` 와 같은 플러그인 폴더). 메뉴 녹화는 보관·합성을 부르지 않는다.
- 결과: `<out>/levelbuilder/levelbuilder_bench.json`·`levelbuilder_record.json`, `videos/`, `keep/`, `logs/`. 실행기는 `<out>/levelbuilder/`
  안에만 쓰고 지운다. `<out>` 이 비었거나 드라이브 루트면 거부하고, 명령행 값에 `"`·줄바꿈·끝 `\` 가 있으면 거부한다.
- 종료 코드: 0 성공, 1 실행 실패(프로세스·CSV·프레임·영상 없음, 시간 초과, 취소), 2 판정 실패.
- 실행 중 `Saved/Config/<플랫폼>/GameUserSettings.ini` 를 `Saved/LevelBuilder/GameUserSettings.bak/` 에 백업했다가 되돌린다.
  `-out` 과 무관한 고정 위치라 강제 종료 뒤 다른 `-out` 으로 돌려도 시작 때 남은 백업을 먼저 복원한다.
- 그래프·비교 이미지는 만들지 않는다(대표 프레임 PNG 와 JSON 까지).

## 테스트

```bash
UnrealEditor-Cmd Test/Test.uproject -ExecCmds="Automation RunTests LevelBuilder.; Quit" -unattended -nullrhi -ReportExportPath=<폴더>
```

- `LevelBuilder.Runtime.*`: 동작 계산, 구현체 찾기, 기본 컴포넌트(즉시·보간·없는 부품), 도우미가 계약으로만 부르는지(대역)
- `LevelBuilder.Contract.*`·`LevelBuilder.ContractBuilt.*`: 위 계약 검사. `Discovery` 가 내장 컴포넌트·대역을 못 찾으면 실패
- `LevelBuilder.TestTools.Driver.*`: 여닫이 구동 액터가 태그로 찾은 대역에 값을 즉시 전하는지, 늦게 붙는 대상, 못 찾을 때 표지 `LEVELBUILDER_DRIVER_NO_TARGET tag=<태그>`,
  자세 사건(`PoseEvents`: 두 주기 open 90°·0 cm, return 0·0, 닫힘 구간의 반복된 0 은 return 아님, 열린 값에서 늦게 찾은 대상은 기준을
  잡지 않음, 없는 부품은 missing, 대상·명세가 없으면 사건 0). 표지 `LEVELBUILDER_DRIVER_POSE event=<open|return|missing> cycle=<n>
  tag=<태그> part=<이름> dloc_cm=<f> drot_deg=<f>`
- `LevelBuilder.Editor.*`: 명세 왕복·버전 거부·검증, BP 빌더(기본 부모·테스트 액터 부모·구현체 없음, 명세가 언로드·재로드 뒤에도
  남는지), 작은 명세 레벨 빌드(PLA 인스턴스 수, 태그, 배치된 문 열기). 임시 경로 `/Game/__LevelBuilderTest` 를 시작·끝에 지운다
