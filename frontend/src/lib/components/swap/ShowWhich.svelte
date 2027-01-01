<script lang="ts" generics="Row">
	/* NOT ON THE GALLERY: it reads its rows from a swap's own routes; its press and its list are `Button` and `ShowMore`, which have their entries. */
	import type { Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { LIST_UNREAD } from './swap';

	interface Props {
		total: number;
		read: (offset: number) => Promise<{ files: Row[]; listed?: number; rest?: string[] }>;
		row: Snippet<[Row]>;
		noun?: string;
	}

	let { total, read, row, noun = 'files' }: Props = $props();

	let open = $state(false);
	let files = $state<Row[]>([]);
	let listed = $state<number | null>(null);
	let rest = $state<string[]>([]);
	const steps = new FirstFew(() => listed ?? total, { held: () => files.length, fetch: more });
	const uid = $props.id();

	async function more(): Promise<void> {
		try {
			const page = await read(files.length);
			files = [...files, ...page.files];
			listed = page.listed ?? null;
			rest = page.rest ?? [];
		} catch (error) {
			toasts.show(LIST_UNREAD, { tone: 'error', failure: error });
		}
	}

	function turn(): void {
		open = !open;
		if (open && files.length === 0) void more();
	}
</script>

<div class="which">
	<Button tone="link" aria-expanded={open} aria-controls="which-{uid}" onclick={turn}>
		Show which
	</Button>
	<div id="which-{uid}">
		{#if open}
			<ul>
				{#each steps.of(files) as one, at (at)}
					<li>{@render row(one)}</li>
				{/each}
			</ul>
			<ShowMore of={steps} {noun} />
			{#each rest as line (line)}<p>{line}</p>{/each}
		{/if}
	</div>
</div>

<style>
	.which {
		font: var(--text-body-sm);
	}

	ul {
		display: grid;
		gap: var(--space-1);
		margin: var(--space-2) 0 0;
		padding: 0;
		list-style: none;
	}

	li {
		overflow-wrap: anywhere;
	}

	p {
		margin: var(--space-1) 0 0;
	}
</style>
