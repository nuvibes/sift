<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { elapsedWords, goodForWords, joined } from './manifest';

	interface Props {
		token: string;
		sentence: string;
		expires?: number | null;
		since?: number | null;
		known?: string | null;
	}

	let { token, sentence, expires = null, since = null, known = null }: Props = $props();

	let now = $state(Date.now() / 1000);
	$effect(() => {
		const timer = setInterval(() => (now = Date.now() / 1000), 1000);
		return () => clearInterval(timer);
	});
	const waited = $derived(joined(elapsedWords(since, now), goodForWords(expires, now)));

	async function copy(): Promise<void> {
		if (await copyText(token)) toasts.show('Token copied');
		else
			toasts.show("Sift couldn't copy the token. Select the token and copy it yourself.", {
				tone: 'error'
			});
	}
</script>

<Panel label="Your Swap token">
	<p class="lede">Send this token to the person you're swapping with.</p>
	<div class="box">
		<Panel tone="recessed" inset="sm">
			<p class="token">{token}</p>
		</Panel>
		<Button icon="content_copy" onclick={() => void copy()}>Copy</Button>
	</div>
	<p class="sentence">{sentence}</p>
	<Empty busy scope="block">Waiting for the other person to join</Empty>
	{#if waited}<p class="sentence">{waited}</p>{/if}
	{#if known}<p class="sentence">{known}</p>{/if}
</Panel>

<style>
	.lede,
	.sentence {
		margin: 0;
	}

	.box {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: start;
		gap: var(--space-3);
	}

	.token {
		margin: 0;
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		overflow-wrap: anywhere;
		user-select: all;
	}

	.sentence {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
