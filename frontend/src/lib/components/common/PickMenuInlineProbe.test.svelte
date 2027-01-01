<script lang="ts">
	import MenuButton from './MenuButton.svelte';
	import PickMenu from './PickMenu.svelte';
	import type { PickAsk, PickChoice } from './verbs';

	interface Props {
		ask: PickAsk;
		onpick: (choice: PickChoice) => void;
		oncreate?: (name: string) => Promise<PickChoice | null>;
		filterAt?: 'top' | 'bottom';
	}

	let { ask, onpick, oncreate, filterAt = 'top' }: Props = $props();
</script>

<MenuButton label="Add a tag" words="Tag" scrolls={false}>
	<PickMenu
		label="Tag"
		icon="shoppingmode"
		kind="tag"
		plural="tags"
		inline
		{filterAt}
		{ask}
		{onpick}
		{oncreate}
	/>
</MenuButton>
