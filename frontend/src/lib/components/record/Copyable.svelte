<script lang="ts">
	import type { Snippet } from 'svelte';
	import { onDestroy } from 'svelte';

	import Pressable from '$lib/components/common/Pressable.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { toasts } from '$lib/shell/toasts.svelte';

	interface Props {
		text: string;
		what?: string;
		class?: string;
		shrinks?: boolean;
		children?: Snippet;
	}

	let { text, what = 'That', class: className = '', shrinks = false, children }: Props = $props();

	const COPIED_MS = 1600;

	let copied = $state(false);
	let copiedFor: ReturnType<typeof setTimeout> | null = null;

	async function copy() {
		if (text === '') return;
		if (!(await copyText(text))) {
			toasts.show(`${what} couldn't be copied`, { tone: 'error' });
			return;
		}
		if (copiedFor) clearTimeout(copiedFor);
		copied = true;
		copiedFor = setTimeout(() => (copied = false), COPIED_MS);
	}

	onDestroy(() => {
		if (copiedFor) clearTimeout(copiedFor);
	});
</script>

<Tooltip label={copied ? 'Copied' : 'Copy'} staysOnPress held={copied && phoneWidth.yes} {shrinks}>
	<Pressable
		class="copyable {className}"
		feedback="wash"
		radius="sm"
		pad="sm"
		onclick={() => void copy()}
	>
		{#if children}{@render children()}{:else}{text}{/if}
	</Pressable>
</Tooltip>

<style>
	:global(.copyable) {
		max-inline-size: 100%;
		min-inline-size: 0;
		font: inherit;
		color: inherit;
		text-align: start;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(button.pressable.copyable) {
			user-select: text;
		}
	}
</style>
