<script lang="ts">
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { undo, undoneLine } from '$lib/organize/organize.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { momentary } from '$lib/tips/greyed';

	type StudioQuestion = components['schemas']['StudioQuestionView'];
	type StudioQuestions = components['schemas']['StudioQuestions'];
	type StudioAnswered = components['schemas']['StudioAnswered'];

	let items = $state<StudioQuestion[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state(false);
	let failure: unknown = $state(null);
	let busy = $state<string | null>(null);

	async function load(): Promise<void> {
		failed = false;
		try {
			const page = await api.get<StudioQuestions>('/stash-boxes/creator-sites');
			items = page.items;
			total = page.total;
		} catch (error) {
			[failed, failure] = [true, error];
		} finally {
			loading = false;
		}
	}

	void load();
	whenChanged(libraryChanges, () => void load());

	function studioDetail(one: StudioQuestion): string {
		const files = one.files === 1 ? '1 file' : `${counted(one.files)} files`;
		return `${files}. ${one.name} is listed as a person in ${counted(one.credited)} of its ${counted(one.scenes)} files.`;
	}

	function where(one: StudioQuestion): string {
		return one.store
			? `This Site's store is ${one.handle} on ${one.site}.`
			: `This Site links to ${one.handle} on ${one.site}.`;
	}

	async function answer(one: StudioQuestion, path: 'username' | 'site'): Promise<void> {
		busy = one.id;
		try {
			const done = await api.post<StudioAnswered>(
				`/stash-boxes/creator-sites/${encodeURIComponent(one.id)}/${path}`,
				{}
			);
			toasts.show(done.pieces?.length ? done.pieces : done.said, {
				tone: 'success',
				action: {
					label: 'Undo',
					run: () =>
						void undo(done.receipt_id).then((back) => {
							toasts.show(undoneLine(back, 'Undone', "Sift couldn't undo that change"));
							void load();
						})
				}
			});
			await load();
		} catch (error) {
			toasts.show([thing('site', one.id, one.name), " couldn't be changed. Try again."], {
				tone: 'error',
				failure: error
			});
		} finally {
			busy = null;
		}
	}
</script>

<section>
	{#if failed}
		<Problem {failure} message="Sift couldn't load these Sites. Reload the page to try again." />
	{:else if loading && items.length === 0}
		<PanelLoading of="cards" />
	{:else if total === 0}
		<Empty scope="page" icon="public" title="No Sites to check">
			Sites from a stash-box that Sift thinks could be a username appear here.
		</Empty>
	{:else}
		<p class="count">
			{total === 1 ? '1 Site to check' : `${counted(total)} Sites to check`}
		</p>
		<CardWall>
			{#each items as one (one.id)}
				<li>
					<DecisionCard>
						{#snippet question()}Is {one.name} a username on {one.site} rather than a Site?{/snippet}
						{#snippet detail()}{studioDetail(one)}{/snippet}
						<p class="where">{where(one)}</p>
						{#snippet answers()}
							<Answers
								yes={{
									label: 'Yes, a username',
									icon: 'check',
									run: () => void answer(one, 'username')
								}}
								rest={[
									{
										label: "No, it's a Site",
										icon: 'close',
										run: () => void answer(one, 'site')
									}
								]}
								about={one.name}
								busy={busy === one.id}
								disabled={momentary(busy !== null && busy !== one.id)}
							/>
						{/snippet}
					</DecisionCard>
				</li>
			{/each}
		</CardWall>
	{/if}
</section>

<style>
	.count {
		margin: 0 0 var(--space-3);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.where {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}
</style>
