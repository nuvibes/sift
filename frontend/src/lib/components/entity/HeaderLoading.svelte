<script lang="ts">
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import type { IconName } from '$lib/design/icons';
	import { bandAway } from './band-away.svelte';

	interface Props {
		kind: string;
		icon: IconName;
		tabs?: number;
		box?: boolean;
		under?: boolean;
	}

	let { kind, icon, tabs = 0, box = false, under = false }: Props = $props();

	const away = $derived(bandAway(kind));
	const look = $derived(!away.on ? 'whole' : phoneWidth.yes ? 'small' : 'away');
</script>

<HeaderSkeleton {icon} {look} {tabs} {box} {under} />
