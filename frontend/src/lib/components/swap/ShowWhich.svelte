<script lang="ts" generics="Row">
	/*
	 * NOT ON THE GALLERY: it reads its rows from a swap's own routes; its press and its list are
	 * `Button` and `ShowMore`, which have their entries.
	 */
	/*
	 * What a count on a swap's screen stands for: "Show which", then a first few, more by a press,
	 * read a page at a time. Nothing is read until it is opened.
	 */
	import type { Snippet } from 'svelte';
	import { Button, FirstFew, ShowMore } from '$lib/components/common';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { LIST_UNREAD } from './swap';

	interface Props {
		/** How many the count says. */
		total: number;
		/** The page of them from `offset` on. */
		read: (offset: number) => Promise<{ files: Row[] }>;
		row: Snippet<[Row]>;
	}

	let { total, read, row }: Props = $props();

	let open = $state(false);
	let files = $state<Row[]>([]);
	const steps = new FirstFew(() => total, { held: () => files.length, fetch: more });
	const uid = $props.id();

	async function more(): Promise<void> {
		try {
			files = [...files, ...(await read(files.length)).files];
		} catch {
			toasts.show(LIST_UNREAD, { tone: 'error' });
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
			<ShowMore of={steps} noun="files" />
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
</style>
