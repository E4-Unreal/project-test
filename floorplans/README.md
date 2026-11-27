# 도면 원본

`dt-space.yaml` 이 디지털 트윈 공간의 유일한 원본이다. 블렌더 파일·FBX·언리얼 에셋은 모두 여기서 다시 만드는 생성물이라
손으로 고친 것은 다음 생성 때 사라진다. YAML 해석 규칙(개구부 `offset` 은 벽 `from` 에서 개구부 중심까지, 벽 끝 연장,
칸 순서)과 사용자 결정·가정값(방 경계 벽, LED 격자, 틀 단면)은 `Test/SourceArt/DTSpace/dtspace_yaml.py` 한 곳에 있다.

## 흐름

1. 블렌더 모델링: YAML → 부품 메시(원점=피벗) → `Test/SourceArt/DTSpace/DTSpace_Models.blend` + `Export/<메시>.fbx`
2. 언리얼 배치: FBX 임포트 → `/Game/DTSpace/LevelInstances/LI_DTSpace_Building`(건물 1채) → 메인 맵 `L_DTSpace` 에 Level Instance 1개
3. 검사·스크린샷

## 다시 만들기(저장소 루트에서)

처음 한 번 PyYAML 을 블렌더·언리얼 공용 폴더에 받는다(언리얼 3.11 은 순수 Python 부분만 쓴다).

```bash
"C:/Program Files/Blender Foundation/Blender 5.2/5.2/python/bin/python.exe" -m pip install \
  --target Test/SourceArt/DTSpace/.pylib "pyyaml==6.0.3" --only-binary :all:
```

```bash
# 1. 블렌더(창 없이). 결과 JSON: Test/SourceArt/DTSpace/Export/models.json (--result 로 바꿈)
blender.exe -b --factory-startup --python Test/SourceArt/DTSpace/build_models.py -- [--render <PNG>]

# 2·3. 언리얼(창 없이). 각 스크립트는 Test/Saved/DTSpace/<build|check|shot>.json(환경 변수 DTSPACE_RESULT_DIR 로 바꿈)에
#      결과를 쓰고 에디터를 끝낸다. 판정은 그 파일의 ok 로 한다(에디터 종료 코드 139 가 가끔 나와도 무시).
UnrealEditor.exe Test/Test.uproject -RenderOffscreen -unattended -nosplash -nosound \
  -ExecutePythonScript=<저장소>/Test/Scripts/build_dtspace_level.py   # check_dtspace_level.py, shot_dtspace.py
```

공용 모듈 테스트: `cd Test/SourceArt/DTSpace && uvx --with pyyaml==6.0.3 pytest -q test_dtspace_yaml.py`

## 레벨 구성

- Level Instance 안 폴더: `Structure/{Floor,Walls,Ceiling,Columns}`, `R01_MonitoringRoom/{Doors/D2,D3, Windows/N1, Lighting}`,
  `R02_TestLab/{Doors/D1, Windows/N2~N5, Lighting}`. 액터 태그 `DT.ID:<원본 ID>`, `DT.Kind:<종류>`.
- 문은 문틀 + 문짝 L·R(피벗=경첩 축, 문틀 안쪽 면), 창은 틀(고정 유리 포함) + 여닫는 칸마다 창짝(위걸이=위 가장자리,
  옆열림=경첩 쪽 세로 가장자리, 미닫이=칸 모서리·레일 ±12.5 mm). 문짝·창짝은 Movable, 상자 충돌(닫힌 문은 막힘).
  벽·바닥·천장·기둥·틀은 "복잡 충돌을 단순 충돌로 사용". 여닫는 로직은 없다.
- 메인 맵 `L_DTSpace`: `Building/LI_DTSpace_Building`, `Environment/`(해·하늘·안개·후처리), `Gameplay/PlayerStart`.

## 알려진 제약

- Packed Level Actor: 블루프린트에 메시를 묶는 함수(`FPackedLevelActorUtils`)가 에디터 Python 에 노출되지 않아 만들지 못한다.
  `create_blueprint_asset_with_parent` 로 만든 빈 블루프린트는 ISM 0 개라 생성 스크립트가 지운다. 묶이더라도 문짝·창짝은
  움직일 수 없고 RectLight 는 빠진다. 필요하면 에디터 UI 의 Packed Level Actor 생성 메뉴로 만든다(이 흐름에서 확인하지 않음).
- 무인 실행(`-unattended`)은 확장성이 Low 로 잡혀 Lumen GI 가 꺼진다. `shot_dtspace.py` 는 촬영 동안 `scalability 3` 을 적용한다.
- 증분 내보내기·키트 파일 분리는 아직 없다(매번 전체 재생성).
