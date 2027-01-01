<script lang="ts" module>
	import type { Snippet } from 'svelte';
	import type { SelectOption } from '$lib/components/common/Select.svelte';

	export interface SettingBlock {
		heading?: string;
		help?: string;
		keys: string[];
		dependsOn?: Record<string, string>;
		pictures?: Record<string, Snippet<[SelectOption]>>;
		tooltips?: Record<string, (value: string) => string | undefined>;
	}
</script>

<script lang="ts">
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import type { SettingsPanel } from './panel.svelte';
	import { needsSetting } from '$lib/tips/greyed';

	interface Props {
		panel: SettingsPanel;
		blocks: SettingBlock[];
		disabled?: boolean;
	}

	let { panel, blocks, disabled = false }: Props = $props();

	function dependencyUnmet(map: Record<string, string> | undefined, key: string): boolean {
		const on = map?.[key];
		return on !== undefined && panel.value(on) !== true;
	}

	function whyGreyed(block: SettingBlock, key: string): string | undefined {
		const on = block.dependsOn?.[key];
		if (on === undefined || !dependencyUnmet(block.dependsOn, key)) return undefined;
		return needsSetting(panel.pick(on)[0]?.label ?? on);
	}

	const drawn = $derived(
		blocks
			.map((block) => ({ ...block, entries: panel.pick(...block.keys) }))
			.filter((block) => block.entries.length > 0)
	);
</script>

{#each drawn as block, at (`${at}:${block.heading ?? block.keys[0]}`)}
	<SettingGroup heading={block.heading} help={block.help}>
		{#each block.entries as entry (entry.key)}
			<SettingRow
				{entry}
				disabled={disabled || dependencyUnmet(block.dependsOn, entry.key)}
				why={whyGreyed(block, entry.key)}
				value={panel.value(entry.key)}
				showHelp={!block.help}
				preview={block.pictures?.[entry.key]}
				tooltip={block.tooltips?.[entry.key]}
				onchange={(next) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
{/each}
