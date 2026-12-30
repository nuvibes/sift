<script lang="ts">
	/* A detail page's head before its thing is here, open or put away as this kind was left. */
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import type { IconName } from '$lib/design/icons';
	import { bandAway } from './band-away.svelte';

	interface Props {
		/** The kind, as `EntityHeader` is told it. */
		kind: string;
		icon: IconName;
		/** How many tabs stand under it; none where the wall draws its own. */
		tabs?: number;
		/** The box beside them, and what the page keeps under the picture. See `HeaderSkeleton`. */
		box?: boolean;
		under?: boolean;
	}

	let { kind, icon, tabs = 0, box = false, under = false }: Props = $props();

	const away = $derived(bandAway(kind));
	const look = $derived(!away.on ? 'whole' : phoneWidth.yes ? 'small' : 'away');
</script>

<HeaderSkeleton {icon} {look} {tabs} {box} {under} />
