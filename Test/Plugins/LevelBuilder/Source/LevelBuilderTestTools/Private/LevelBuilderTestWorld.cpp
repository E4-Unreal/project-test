#include "LevelBuilderTestWorld.h"

#include "Engine/Engine.h"
#include "Engine/World.h"
#include "UObject/Package.h"
#include "GameFramework/Actor.h"
#include "GameFramework/WorldSettings.h"

FLevelBuilderTestWorld::FLevelBuilderTestWorld()
{
	const FName Name = MakeUniqueObjectName(nullptr, UWorld::StaticClass(), TEXT("LevelBuilderTestWorld"),
		EUniqueObjectNameOptions::GloballyUnique);
	FWorldContext& Context = GEngine->CreateNewWorldContext(EWorldType::Game);
	World = UWorld::CreateWorld(EWorldType::Game, false, Name, GetTransientPackage());
	World->AddToRoot();
	Context.SetCurrentWorld(World);
	World->InitializeActorsForPlay(FURL());
	World->BeginPlay();
	// 게임 모드 없이도 BeginPlay 상태로 만든다(그래야 스폰한 액터가 BeginPlay·틱을 받는다)
	World->GetWorldSettings()->NotifyBeginPlay();
}

FLevelBuilderTestWorld::~FLevelBuilderTestWorld()
{
	if (!World)
	{
		return;
	}
	World->EndPlay(EEndPlayReason::LevelTransition);
	GEngine->ShutdownWorldNetDriver(World);
	World->DestroyWorld(true);
	World->SetPhysicsScene(nullptr);
	GEngine->DestroyWorldContext(World);
	World->RemoveFromRoot();
	World = nullptr;
}

void FLevelBuilderTestWorld::Tick(float DeltaSeconds) const
{
	// 틱 함수는 엔진 프레임마다 한 번만 돈다. 테스트 안에서 여러 번 틱하려면 프레임 번호를 올린다
	++GFrameCounter;
	World->Tick(LEVELTICK_All, DeltaSeconds);
}

AActor* FLevelBuilderTestWorld::Spawn(UClass* ActorClass) const
{
	FActorSpawnParameters Params;
	Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	return World->SpawnActor<AActor>(ActorClass, FTransform::Identity, Params);
}
