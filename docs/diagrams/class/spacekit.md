# spacekit 모델 (클래스)

```mermaid
---
title: spacekit 모델 (클래스)
---
classDiagram
  class SpaceConfig {
    +space_id: str
    +asset_name: str
    +rooms: dict
    +opening_rooms: dict
    +exterior_walls: list
    +captures: list
    +load(space_dir) SpaceConfig
  }
  class Capture {
    +name: str
    +kind: str
    +eye: tuple
    +at: tuple
    +open: bool
    +hide: tuple
  }
  class Groups {
    <<module groups>>
    +GROUPS: tuple
    +MOUNT_GROUPS: dict
    +groups_for(kind) tuple
  }
  class Model {
    +parts: dict
    +placements: list
    +rooms: dict
    +openings: dict
    +config: SpaceConfig
    +captures: tuple
  }
  class Part {
    +name: str
    +kind: str
    +boxes: tuple
    +collision: str
    +nanite: bool
    +bounds()
  }
  class Placement {
    +label: str
    +ident: str
    +mesh: str
    +location: tuple
    +yaw: float
    +folder: str
    +movable: bool
    +attach_to: str
    +open: Pose
    +groups: tuple
  }
  class Opening {
    +ident: str
    +kind: str
    +swing: str
    +room: str
  }
  class OpenPose {
    <<module open_pose>>
    +door_open_yaw(opening, side) float
    +sash_open(opening, cell, wall, room) Pose
  }
  SpaceConfig ..> Model : build_model
  SpaceConfig *-- Capture
  Groups ..> Placement : groups
  Groups ..> Capture : hide 검증
  Model *-- Part
  Model *-- Placement
  Model *-- Opening
  OpenPose ..> Opening
  OpenPose ..> Placement : open
```
