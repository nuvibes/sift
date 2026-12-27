<script lang="ts">
	/* NOT ON THE GALLERY: it reads the library; its press and its list are `Button` and `ShowMore`. */
	/* The files a merge moves, by name: read from each thing going in turn, a page at a time, once
	 * somebody asks to see each. */
	/* LIVE: nothing moves it (the files behind a count read once as the sheet opens, dropped with it) */
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { Button, FirstFew, Problem, ShowMore } from '$lib/components/common';
	import { FIRST_FEW } from '$lib/components/common/first-few';
	import { counted } from '$lib/entity/entity-counts';
	import type { MergeableKind } from '$lib/entity/merge.svelte';

	interface Props {
		kind: MergeableKind;
		/** The things going, whose files these are. */
		ids: readonly string[];
		/** How many files the count beside this says. */
		total: number;
	}

	let { kind, ids, total }: Props = $props();

	/** Each kind's filter on the library's own listing. */
	const FIELD: Record<MergeableKind, string> = { person: 'people', site: 'sites', song: 'songs' };
	const A_PAGE = 50;

	let open = $state(false);
	let files = $state<{ id: string; name: string }[]>([]);
	let failed = $state(false);
	let failure: unknown = $state(null);
	/** Which thing going is read next, and from where; past the last, all is read. */
	let at = $state(0);
	let offset = 0;

	const listed = $derived(at < ids.length ? Math.max(total, files.length) : files.length);
	const unlisted = $derived(Math.max(0, total - listed));
	const steps = new FirstFew(() => listed, {
		held: () => files.length,
		fetch: () => readTo(files.length + 1)
	});
	const uid = $props.id();

	/** Reads on until `wanted` are held or nothing is left: a page may hold only files listed already. */
	async function readTo(wanted: number): Promise<void> {
		failed = false;
		try {
			while (at < ids.length && files.length < wanted) {
				const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
					query: { [FIELD[kind]]: ids[at], sort: 'name_az', limit: A_PAGE, offset }
				});
				/* A file on two of them is one file. */
				const held = new Set(files.map((file) => file.id));
				const fresh = page.items.filter((file) => !held.has(file.id));
				files = [
					...files,
					...fresh.map((file) => ({ id: file.id, name: file.original_filename ?? 'A file' }))
				];
				offset += page.items.length;
				if (page.items.length === 0 || offset >= page.total) {
					at += 1;
					offset = 0;
				}
			}
		} catch (error) {
			[failed, failure] = [true, error];
		}
	}

	function turn(): void {
		open = !open;
		if (open && files.length === 0) void readTo(FIRST_FEW);
	}
</script>

<div class="moving">
	<Button tone="link" aria-expanded={open} aria-controls="moving-{uid}" onclick={turn}>
		Show each
	</Button>
	<div id="moving-{uid}">
		{#if open}
			<ul>
				{#each steps.of(files) as file (file.id)}
					<li>{file.name}</li>
				{/each}
			</ul>
			<ShowMore of={steps} noun="files" />
			{#if unlisted > 0 && steps.shown === files.length}
				<p>
					{counted(unlisted)} more
					{ids.length > 1 ? "are counted twice or can't be listed here" : "can't be listed here"}
				</p>
			{/if}
			<Problem {failure} message={failed ? "The files couldn't be loaded. Try again." : null} />
		{/if}
	</div>
</div>

<style>
	.moving {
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
