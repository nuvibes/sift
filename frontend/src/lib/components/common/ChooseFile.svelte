<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ChooseFile',
		category: 'control',
		role: 'the button in front of the site file and folder picker',
		basis: 'site:<input type=file>',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no such primitive. */
	// quirk: A display: none file input leaves the keyboard order, and the same file chosen again fires no change
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';
	import type { ButtonTone } from './Button.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		onchoose?: (file: File) => void;
		onchooseAll?: (files: File[]) => void;
		multiple?: boolean;
		directory?: boolean;
		children: Snippet;
		accept?: string;
		tone?: ButtonTone;
		icon?: IconName;
		disabled?: boolean;
		busy?: boolean;
		label?: string;
	}

	let {
		onchoose,
		onchooseAll,
		multiple = false,
		directory = false,
		children,
		accept,
		tone = 'secondary',
		icon,
		disabled = false,
		busy = false,
		label = 'Choose a file'
	}: Props = $props();

	let input = $state<HTMLInputElement | null>(null);

	function chosen(event: Event) {
		const element = event.currentTarget as HTMLInputElement;
		const files = [...(element.files ?? [])];
		element.value = '';
		if (files.length === 0) return;
		onchooseAll?.(files);
		if (files[0]) onchoose?.(files[0]);
	}
</script>

<span class="choose">
	<input
		bind:this={input}
		class="unseen"
		type="file"
		{accept}
		multiple={multiple || directory}
		{...directory ? { webkitdirectory: true } : {}}
		aria-label={label}
		onchange={chosen}
		{disabled}
	/>
	<Button type="button" {tone} {icon} {disabled} {busy} onclick={() => input?.click()}>
		{@render children()}
	</Button>
</span>

<style>
	.choose {
		display: inline-flex;
		position: relative;
	}
</style>
