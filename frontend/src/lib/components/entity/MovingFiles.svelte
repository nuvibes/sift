<script lang="ts">
	/* NOT ON THE GALLERY: it reads the library; its press and its list are `Button` and `ShowMore`. */
	/* LIVE: nothing moves it (the files behind a count read once as the sheet opens, dropped with it) */
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import Button from '$lib/components/common/Button.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { FIRST_FEW } from '$lib/components/common/first-few';
	import { counted } from '$lib/entity/entity-counts';
	import type { MergeableKind } from '$lib/entity/merge.svelte';

	interface Props {
		kind: MergeableKind;
		ids: readonly string[];
		total: number;
	}

	let { kind, ids, total }: Props = $props();

	const FIELD: Record<MergeableKind, string> = { person: 'people', site: 'sites', song: 'songs' };
	const A_PAGE = 50;

	let open = $state(false);
	let files = $state<{ id: string; name: string }[]>([]);
	let failed = $state(false);
	let failure: unknown = $state(null);
	let at = $state(0);
	let offset = 0;

	const listed = $derived(at < ids.length ? Math.max(total, files.length) : files.length);
	const unlisted = $derived(Math.max(0, total - listed));
	const steps = new FirstFew(() => listed, {
		held: () => files.length,
		fetch: () => readTo(files.length + 1)
	});
	const uid = $props.id();

	async function readTo(wanted: number): Promise<void> {
		failed = false;
		try {
			while (at < ids.length && files.length < wanted) {
				const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
					query: { [FIELD[kind]]: ids[at], sort: 'name_az', limit: A_PAGE, offset }
				});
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
					{ids.length > 1 ? "are counted more than once or can't show here" : "can't show here"}
				</p>
			{/if}
			<Problem {failure} message={failed ? "Sift couldn't load the files. Try again." : null} />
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
