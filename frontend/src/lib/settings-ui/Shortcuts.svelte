<script lang="ts">
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import KeyRows from '$lib/components/KeyRows.svelte';
	import { shortcutsByArea } from '$lib/shell/shortcuts';
	import SettingGroup from './SettingGroup.svelte';

	const AREAS = shortcutsByArea();
	const KEYS = AREAS.flatMap((group) => group.shortcuts.map((one) => one.shown));
</script>

<header>
	<p class="lede" id="shortcuts.keys">
		Shortcuts only work on the page they're for, and not while you're typing.
	</p>
</header>

{#each AREAS.filter((group) => !(phoneWidth.yes && group.area === 'Theater')) as group (group.area)}
	<SettingGroup heading={group.area}>
		<KeyRows shortcuts={group.shortcuts} widest={KEYS} />
	</SettingGroup>
{/each}

<style>
	.lede {
		margin: var(--space-2) 0 var(--space-6);
	}
</style>
