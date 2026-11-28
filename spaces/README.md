# 공간 원본

현실 공간 하나가 폴더 하나(`spaces/<공간 id>/`)다. 언리얼 레벨·블렌더 파일·FBX 는 모두 이 폴더에서 다시 만드는
생성물이라, 손으로 고친 것은 다음 생성 때 사라진다. 도구는 `levelbuilder/`(사용법은 `levelbuilder/README.md`)에 있고 공간
이름을 모른다.

## 역할

| 누가 | 하는 일 | 만드는 것 |
|---|---|---|
| 사용자 | 실측 수치(W×D×H)·사진 제공(대화나 파일) | 없음 |
| Claude | 받은 값 기록, 도면·설정·검사 기준 작성, 결과 사진과 실제 사진 대조 | `survey/`, `floorplan.yaml`, `scene.yaml`, `expect.yaml` |
| 스크립트 | 모델링, 레벨 생성, 검사, 촬영 | `build/<id>/`, `/Game/Spaces/<AssetName>` |

사용자가 YAML 을 쓰거나 고치는 일은 없다.

## 폴더

```
spaces/<id>/
  survey/measurements.yaml   # 받은 수치·진술 그대로(고치지 않음): 값, 단위, 안목/중심, 출처(세션·날짜), 원문 확인 여부
  survey/photos/             # 받은 사진(EXIF 지운 뒤, 일반 git)
  floorplan.yaml             # 공간 도면(벽 중심선 m). 가정값은 요소마다 assumed
  scene.yaml                 # 도면에 없는 공간별 값(방 폴더, 소속 지정, 외벽, 조명, 환경, 촬영 시점, 벤치)
  expect.yaml                # 독립 검사 기준(평면도·기록에서 손으로 옮긴 값)
```

## Claude 작성 절차

순서는 기록 → 도면 → scene → expect → 실행 → 대조다. 매번 같은 방식으로 한다.

1. **기록(`survey/measurements.yaml`)**
   - 입력은 사용자의 수치와 사진뿐이다. 받은 값을 고치지 않고 옮긴다. 환산·반올림·추정은 여기서 하지 않는다.
   - 항목마다 `value`, `unit`(cm·m), `basis`(`inner` 안목 · `center` 중심선 · `size` 부재 외형), `source`(세션 id·날짜·턴과
     원문 인용), `original_confirmed`(원문을 직접 봤으면 true)를 적는다.
   - 수치가 아닌 진술(재질, 개폐 방식)은 `statements` 에, 찾지 못한 값은 `unconfirmed` 에 적는다. 새로 지어내지 않는다.
2. **도면(`floorplan.yaml`)**
   - building-floorplan 스킬 규칙으로 만든다(실측 안목 → 벽 중심선, 원점은 외벽 중심선 교점, 좌표 m).
   - 기록에 없는 값은 요소의 `assumed: [<키>]` 에 적는다. 어느 값이 실측이고 어느 값이 추정인지가 파일에 남아야 한다.
   - 해석 규칙: 개구부 `offset` 은 벽 `from` 에서 개구부 중심까지, 창 `panels.rows` 는 아래→위, `cols` 는 벽 `from`→`to`.
     문 `swing` 은 `double-left|double-right`(벽 진행 방향 왼쪽 법선 쪽으로 열림)만 지원한다. 방 윤곽은 축 정렬 직사각형만 된다.
   - 개구부 동작(선택): `open_angle`(도, 0 초과 180 이하, 없으면 scene `opening_defaults`), `open_to`(창만 `inside|outside`,
     기본 바깥. 문은 `swing` 이 방향을 정해 `open_to` 를 쓰면 오류), `open_distance`(미닫이 이동 m, 기본은 끝까지: 이웃 미닫이 칸의 맑은 폭 − 창틀 절반,
     창짝이 반대편 창틀 안쪽 면에 닿는 자리. 이웃 미닫이 칸이 없는 미닫이는 꼭 지정).
   - 문·창 BP 클래스(선택): `parent`(Actor 자식 클래스 경로), `component`(계약 구현 컴포넌트 클래스 경로). scene `level_builder` 를 덮는다.
3. **설정(`scene.yaml`)**
   - 없는 키는 기본값을 쓴다(`levelbuilder/lb_plan/scene.py`): 방 폴더 `<방 id>_<도면 name>`, 외벽 없음, 조명 없음,
     해 10000 lux·실내 EV100 9.5, 방마다 자동 시점 + 위 시점 + 열림 미리보기.
   - 두 방 사이 벽(칸막이)의 문·창은 `opening_rooms` 로 소속을 정한다. 빠지면 생성이 오류로 멈춘다.
   - 열림 각도 기본값 `opening_defaults`(선택): `door_angle`(90), `top_hung_angle`(25), `side_hung_angle`(30), 단위 도.
   - 문·창 BP 클래스 `level_builder`(선택): `door_parent`·`window_parent`(Actor 자식), `opening_component`(계약 구현 컴포넌트).
     비면 LevelBuilder 플러그인 설정(프로젝트 설정 > Plugins > Level Builder)을 쓴다.
   - 사진에서 추정한 값(조명 크기·밝기 등)은 `assumed` 에 적는다.
   - 촬영 시점 `captures[]`: `name`, `kind`(`view`|`top`), `eye`·`at`(view, 원본 좌표 m), `fov`, `ev100`, `open`(문·창 연 자세),
     `hide`(그 시점에서 숨길 토글 그룹 목록: `ceiling`, `ceiling_devices`, 모르는 그룹은 오류). 위 시점은 보통
     `hide: [ceiling]`(천장만 숨기고 장치는 보임)이고, 같은 위치에서 `hide` 만 다른 시점을 두면 토글 검사가 그 사진 쌍을 비교한다
     (예: dt-space 의 `top`·`top_bare`·`top_closed`).
   - 벤치 `bench:`(선택): 공용 기본값 `levelbuilder/bench_defaults.yaml` 에서 바꿀 것만 쓴다. 방마다 `cameras[]`
     (`name`·`eye`·`at`·`fov`, 원본 좌표 m, 이름은 영문·숫자·밑줄, 고정 카메라)와 `turn_eye`(회전 시퀀스 눈 `[x, y]` m,
     기본 방 가운데, 높이는 `eye_z`. 방 가운데가 기둥 등에 막힐 때만 쓴다), 그 밖에 `resolutions`·`variants`(`spNN` 내부 해상도 %
     또는 진단 판)·`segments`(`warmup_s`·`turn_s`·`tilt_s`·`tilt_pitch`·`settle_s`)·`static_times`·`static_lookup_pitch`.
     고정 카메라를 안 쓰면 그 방 실내 촬영 시점, 그것도 없으면 방 가운데. 옛 `sequence_camera` 는 오류다. 검증은 `levelbuilder/lb_bench/config.py`.
4. **검사 기준(`expect.yaml`)**
   - 실측·사진·평면도에서 **독립적으로** 손으로 옮긴 값만 쓴다. 모듈 계산 결과를 복사하지 않는다.
   - 벽·개구부 범위, 개구부 소속 방, 피벗, 문 열림 방위(`open_side`), 창 열림 방위(`window_out_side`), 액터 경계,
     트레이스. pytest 와 언리얼 검사가 같은 파일을 읽는다.
5. **실행**: `uv run --script levelbuilder/lb.py <id> all`(결과 `ok:true` 까지)
6. **대조와 보고**
   - `build/<id>/shots/` 의 결과 사진과 실제 사진을 나란히 보고 다른 곳(문·창 위치, 열림 방향, 색)을 적는다.
   - 다르면 도면·scene 을 고쳐 다시 실행한다. 기록(`survey/`)은 고치지 않는다.
   - 사용자에게 결과 사진과 **가정값 목록**(`assumed`·`unconfirmed`)을 보고하고, 해소할 실측·사진을 요청한다.

## 사진 커밋 전 확인

1. EXIF(GPS·기기 정보)를 지운다. 픽셀만 새 이미지로 옮겨 저장한다.

   ```bash
   uvx --with pillow python -c "import sys; from PIL import Image; im = Image.open(sys.argv[1]); \
     clean = Image.new(im.mode, im.size); clean.putdata(list(im.getdata())); clean.save(sys.argv[2])" in.jpg out.jpg
   ```

2. 화면(모니터 내용), 문서, 사람 얼굴, 이름표가 찍혔는지 눈으로 본다. 있으면 가리거나 빼고, 사용자에게 알린다.
3. 동영상은 그대로 커밋하지 않는다. 필요한 장면만 사진으로 뽑아 1~2 를 거친다.

## 새 공간 추가

1. 위 작성 절차 1~4 로 `spaces/<id>/` 를 만든다(`scene.yaml`·`expect.yaml` 은 필요한 키만).
2. `uv run --script levelbuilder/lb.py <id> all` 을 돌린다(처음 한 번은 `setup`).
3. `uvx --with pyyaml==6.0.3 pytest -q levelbuilder/tests` 가 새 공간의 `expect.yaml` 로도 돈다.
