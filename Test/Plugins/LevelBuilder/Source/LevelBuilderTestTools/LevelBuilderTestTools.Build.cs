using UnrealBuildTool;

// 테스트 전용(DeveloperTool): 개발·디버그 빌드와 -game 실행에는 들어가고 Shipping 에서는 빠진다.
public class LevelBuilderTestTools : ModuleRules
{
	public LevelBuilderTestTools(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[]
		{
			"Core",
			"CoreUObject",
			"Engine",
			"LevelBuilderRuntime"
		});

		PrivateDependencyModuleNames.AddRange(new string[]
		{
			"AssetRegistry"
		});
	}
}
