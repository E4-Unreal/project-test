# lb_plan 모델 (클래스)

```mermaid
---
title: lb_plan 모델 (클래스)
---
classDiagram
  class SceneConfig {
    +space_id: str
    +asset_name: str
    +rooms: dict
    +opening_rooms: dict
    +exterior_walls: list
    +captures: list
    +load(space_dir) SceneConfig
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
  class SpaceModel {
    +parts: dict
    +placements: list
    +rooms: dict
    +openings: dict
    +config: SceneConfig
    +captures: tuple
  }
  class PartMesh {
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
    +open: Motion
    +groups: tuple
  }
  class Opening {
    +ident: str
    +kind: str
    +swing: str
    +room: str
  }
  class OpenPose {
    <<module motion>>
    +door_open_yaw(opening, side) float
    +sash_open(opening, cell, wall, room) Motion
  }
  SceneConfig ..> SpaceModel : build_model
  SceneConfig *-- Capture
  Groups ..> Placement : groups
  Groups ..> Capture : hide 검증
  SpaceModel *-- PartMesh
  SpaceModel *-- Placement
  SpaceModel *-- Opening
  OpenPose ..> Opening
  OpenPose ..> Placement : open
```
