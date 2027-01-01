<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { deviceWords } from './manifest';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		code: string;
		device?: string | null;
		name?: string | null;
		known?: string | null;
		busy?: boolean;
		onanswer: (match: boolean) => void;
		children?: Snippet;
	}

	let {
		code,
		device = null,
		name = null,
		known = null,
		busy = false,
		onanswer,
		children
	}: Props = $props();
	const who = $derived(deviceWords(name, device));
</script>

<Panel label="The code">
	<p class="lede">
		Check that the other person sees the same code. This makes sure nobody else is using the token.
	</p>
	<p class="code" aria-label="The code, {code.split('').join(' ')}">{code}</p>
	{#if who}
		<p class="device">The other person's device: {who}</p>
	{/if}
	{#if known}
		<p class="device">{known}</p>
	{/if}
	<p class="how">
		Compare the code with the other person in your chat or on a call. If the codes are different,
		someone else has the token, so click They don't match.
	</p>
	{@render children?.()}
	<div class="answers">
		<Button
			tone={phoneWidth.yes ? 'secondary' : 'quiet'}
			disabled={momentary(busy)}
			onclick={() => onanswer(false)}
		>
			They don't match
		</Button>
		<Button tone="primary" disabled={momentary(busy)} onclick={() => onanswer(true)}>
			They match
		</Button>
	</div>
</Panel>

<style>
	.lede,
	.device,
	.how {
		margin: 0;
	}

	.code {
		margin: var(--space-2) 0;
		font: var(--text-display-lg);
		letter-spacing: 0.3em;
		font-variant-numeric: tabular-nums;
	}

	.device {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.answers {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
