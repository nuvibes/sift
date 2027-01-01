<script lang="ts">
	import Note, { type NoteTone } from './Note.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		tone?: NoteTone;
		icon?: IconName;
		words?: string;
	}

	let { tone, icon, words = 'A thing worth knowing.' }: Props = $props();
</script>

{#if tone !== undefined && icon !== undefined}
	<Note {tone} {icon}>{words}</Note>
{:else if tone !== undefined}
	<Note {tone}>{words}</Note>
{:else}
	<Note>{words}</Note>
{/if}
