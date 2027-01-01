<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { goto } from '$app/navigation';
	import { ApiError } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import PickMenu from '$lib/components/common/PickMenu.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { askPeople, makePerson } from '$lib/people/people-picker';
	import { joinedTo } from '$lib/people/typed-person';
	import type { PickChoice } from '$lib/components/common/verbs';
	import { usernames as writes, type Username } from '$lib/people/usernames.svelte';
	import { usernameArt } from '$lib/entity/creator-art.svelte';
	import { sizeOf } from '$lib/entity/entity-counts';
	import { size } from '$lib/library/facts';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		usernames: readonly Username[];
		onchanged?: () => void;
	}

	let { usernames, onchanged }: Props = $props();

	let unseen = $state(new Set<string>());

	let open = $state<Username | null>(null);

	let editingId = $state(false);
	let typedId = $state('');
	let idProblem = $state<string | null>(null);
	let confirmingId = $state(false);
	let savingId = $state(false);

	let typedName = $state('');
	let typedPage = $state('');
	let detailsProblem = $state<string | null>(null);
	let savingDetails = $state(false);

	let choosing = $state(false);
	let parting = $state(false);

	const ID_SHAPE = /^\d{1,20}$/;

	function shownAs(one: Username): string {
		return one.username.trim() || one.display_name?.trim() || 'No username';
	}

	function filesText(count: number): string {
		return count === 1 ? '1 file' : `${count.toLocaleString()} files`;
	}

	function siteOf(one: Username): string {
		return one.site_name ?? 'the Site';
	}

	function idHelp(one: Username): string {
		return (
			`The permanent ID ${siteOf(one)} gives this username. It stays the same if the username ` +
			'changes, so Sift uses it to match new downloads to the correct Person.'
		);
	}

	function idLabel(one: Username): string {
		return one.site_name ? `${one.site_name} ID` : 'ID';
	}

	function aboutOf(one: Username): string {
		const what = one.site_name ? `A username on ${one.site_name}.` : 'A username.';
		const posted =
			one.asset_count === 1
				? '1 file from this username'
				: `${one.asset_count.toLocaleString()} files from this username`;
		const bytes = one.asset_count > 0 ? size(sizeOf(one)) : null;
		return `${what} ${posted}${bytes ? `, ${bytes} in all` : ''}.`;
	}

	function filesOf(one: Username): string {
		return `/browse?username=${encodeURIComponent(one.id)}`;
	}

	function show(one: Username) {
		open = one;
		editingId = false;
		typedId = '';
		idProblem = null;
		typedName = one.display_name ?? '';
		typedPage = one.url ?? '';
		detailsProblem = null;
	}

	function landed(now: Username) {
		open = now;
		onchanged?.();
	}

	function refusal(error: unknown, ours: string): string {
		return error instanceof ApiError && error.status === 409 && error.detail
			? error.detail
			: faultOr(error, ours);
	}

	function editId() {
		if (!open) return;
		typedId = open.number ?? '';
		idProblem = null;
		editingId = true;
	}

	function askToSaveId() {
		const one = open;
		const number = typedId.trim();
		if (!one || !number) return;
		if (!ID_SHAPE.test(number)) {
			idProblem = 'An ID can only contain numbers.';
			return;
		}
		idProblem = null;
		if (one.number && number !== one.number) {
			confirmingId = true;
			return;
		}
		void saveId(false);
	}

	async function saveId(replacing: boolean) {
		confirmingId = false;
		const one = open;
		const number = typedId.trim();
		if (!one || !number || savingId) return;
		savingId = true;
		try {
			const saved = await writes.save(one.id, { number, replaceNumber: replacing });
			editingId = false;
			typedId = '';
			landed(saved);
			toasts.show('ID saved', { tone: 'success' });
		} catch (error) {
			idProblem = refusal(error, "Sift couldn't save that ID. Try again.");
		} finally {
			savingId = false;
		}
	}

	async function saveDetails() {
		const one = open;
		if (!one || savingDetails) return;
		savingDetails = true;
		detailsProblem = null;
		try {
			const saved = await writes.save(one.id, {
				display_name: typedName.trim() || null,
				url: typedPage.trim() || null
			});
			landed(saved);
			toasts.show('Username details saved', { tone: 'success' });
		} catch (error) {
			detailsProblem =
				error instanceof ApiError && error.status === 422
					? 'A link needs to start with http:// or https://.'
					: faultOr(error, "Sift couldn't save the username details.");
		} finally {
			savingDetails = false;
		}
	}

	async function belongsTo(who: PickChoice) {
		const one = open;
		if (!one || choosing) return;
		choosing = true;
		try {
			const joined = await writes.attach(one.id, joinedTo(who));
			landed({ ...one, person_id: joined.person_id, person_name: joined.person_name });
			toasts.show(
				[
					thing('username', one.id, shownAs(one)),
					' is ',
					joined.person_id
						? thing('person', joined.person_id, joined.person_name ?? '')
						: 'this Person'
				],
				{ tone: 'success' }
			);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't assign that username"), {
				tone: 'error',
				failure: error
			});
		} finally {
			choosing = false;
		}
	}

	async function takeOff() {
		const one = open;
		if (!one || parting) return;
		parting = true;
		try {
			await writes.detach(one.id);
			open = null;
			toasts.show(
				[
					thing('username', one.id, shownAs(one)),
					' was removed from ',
					one.person_id ? thing('person', one.person_id, one.person_name ?? '') : 'this Person'
				],
				{ tone: 'success' }
			);
			onchanged?.();
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't remove that username from the Person"), {
				tone: 'error',
				failure: error
			});
		} finally {
			parting = false;
		}
	}
</script>

{#if usernames.length > 0}
	<ul class="usernames" aria-label="Usernames">
		{#each usernames as one (one.id)}
			{@const art = unseen.has(one.id) ? null : usernameArt(one)}
			<li>
				{#if art}
					<img
						class="mark"
						src={art}
						alt=""
						loading="lazy"
						decoding="async"
						onerror={() => (unseen = new Set([...unseen, one.id]))}
					/>
				{/if}
				<Button tone="link" aria-label="{shownAs(one)}, username details" onclick={() => show(one)}>
					{shownAs(one)}
				</Button>
				<span class="facts">
					{#if one.asset_count > 0}
						posted <a
							class="files"
							href={filesOf(one)}
							aria-label="{filesText(one.asset_count)} posted under {shownAs(one)}"
						>
							{filesText(one.asset_count)}
						</a>
					{/if}
					{#if one.number}
						{#if one.asset_count > 0}&middot;{/if}
						<span class="id">ID {one.number}</span>
					{/if}
				</span>
			</li>
		{/each}
	</ul>
{/if}

<Modal
	open={open !== null}
	onOpenChange={(next) => {
		if (!next) open = null;
	}}
	title={open ? `${shownAs(open)}${open.site_name ? ` on ${open.site_name}` : ''}` : 'Username'}
	description={open ? aboutOf(open) : ''}
>
	{#snippet children()}
		{#if open}
			<section class="line" aria-label="Who this username belongs to">
				<p class="about">
					{open.person_name ? `Belongs to ${open.person_name}` : "Doesn't belong to anyone yet"}
				</p>
				{#if session.isAdmin}
					<div class="line-actions">
						<MenuButton
							label="Who is {shownAs(open)}?"
							disabled={momentary(choosing)}
							scrolls={false}
						>
							{#snippet trigger({ props })}
								<Button {...props} tone="secondary" busy={choosing} type="button">
									{open?.person_id ? 'Choose another Person' : 'Choose a Person'}
								</Button>
							{/snippet}
							<PickMenu
								label="Add as Person"
								icon="person_add"
								kind="person"
								plural="People"
								inline
								ask={askPeople}
								onpick={(choice) => void belongsTo(choice)}
								oncreate={makePerson}
							/>
						</MenuButton>
						{#if open.person_id}
							<Button tone="ghost" icon="close" busy={parting} onclick={() => void takeOff()}>
								Remove from {open.person_name ?? 'this Person'}
							</Button>
						{/if}
					</div>
				{/if}
			</section>

			<section class="line" aria-label={idLabel(open)}>
				{#if open.number && !editingId}
					<p class="about">{idLabel(open)} {open.number}</p>
					{#if open.number_said}<p class="said">{open.number_said}</p>{/if}
					{#if session.isAdmin}
						<div class="line-actions">
							<Button tone="secondary" icon="edit" onclick={editId}>Edit ID</Button>
						</div>
					{/if}
				{:else if session.isAdmin}
					<form
						class="field"
						onsubmit={(event) => {
							event.preventDefault();
							askToSaveId();
						}}
					>
						<Field label={idLabel(open)} help={idHelp(open)} error={idProblem ?? undefined}>
							{#snippet control({ id, describedBy, invalid })}
								<TextInput
									{id}
									{describedBy}
									{invalid}
									type="text"
									inputmode="numeric"
									autocomplete="off"
									bind:value={typedId}
								/>
							{/snippet}
						</Field>
						<div class="line-actions">
							{#if editingId}
								<Button tone="ghost" onclick={() => (editingId = false)}>Cancel</Button>
							{/if}
							<Hint onlyWhy heading="Save ID" sentence={typedId.trim() ? '' : GREYED.noId}>
								<Button
									type="submit"
									tone="secondary"
									icon="save"
									busy={savingId}
									disabled={!typedId.trim()}
								>
									Save ID
								</Button>
							</Hint>
						</div>
					</form>
				{/if}
			</section>

			{#if session.isAdmin}
				<form
					class="line field"
					aria-label="How {siteOf(open)} shows this username"
					onsubmit={(event) => {
						event.preventDefault();
						void saveDetails();
					}}
				>
					<Field label="Display name" help="The display name on {siteOf(open)}.">
						{#snippet control({ id, describedBy, invalid })}
							<TextInput {id} {describedBy} {invalid} autocomplete="off" bind:value={typedName} />
						{/snippet}
					</Field>
					<Field
						label="Page link"
						help="This username's page on {siteOf(open)}."
						error={detailsProblem ?? undefined}
					>
						{#snippet control({ id, describedBy, invalid })}
							<TextInput
								{id}
								{describedBy}
								{invalid}
								type="url"
								autocomplete="off"
								bind:value={typedPage}
							/>
						{/snippet}
					</Field>
					<div class="line-actions">
						<Button type="submit" tone="secondary" icon="save" busy={savingDetails}>Save</Button>
					</div>
				</form>
			{/if}

			<p class="said">
				You can't edit the username itself, because Sift used it to file these downloads. If it
				changes on the Site, Sift recognizes it by its ID.
			</p>

			{#if open.asset_count > 0}
				<div class="actions">
					<Button
						tone="primary"
						onclick={() => {
							const where = open ? filesOf(open) : null;
							open = null;
							if (where) void goto(where);
						}}
					>
						{open.asset_count === 1
							? 'Show the file'
							: `Show the ${open.asset_count.toLocaleString()} files`}
					</Button>
				</div>
			{/if}
		{/if}
	{/snippet}
</Modal>

<ConfirmDialog
	bind:open={confirmingId}
	title={open ? `Change the ${idLabel(open)}?` : 'Change the ID?'}
	consequence="Sift uses this ID to match new downloads, so a wrong ID adds them to the wrong Person. This doesn't affect files you already have."
	confirmLabel="Save ID"
	destructive={false}
	onconfirm={() => void saveId(true)}
/>

<style>
	.usernames {
		list-style: none;
		margin: var(--space-1) 0 0;
		padding: var(--space-2) 0 0;
		border-block-start: 1px solid var(--sift-line);
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.usernames li {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		column-gap: var(--space-2);
		min-inline-size: 0;
	}

	.usernames li > :global(.btn) {
		min-inline-size: 0;
		max-inline-size: 100%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.mark {
		inline-size: var(--space-5);
		block-size: var(--space-5);
		border-radius: var(--radius-sm);
		object-fit: contain;
		align-self: center;
	}

	.facts {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: baseline;
		column-gap: var(--space-1);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-3);
	}

	.facts .files,
	.facts .id {
		white-space: nowrap;
	}

	.line {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0 0 var(--space-4);
	}

	.line-actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.about {
		margin: 0;
		font: var(--text-body);
	}

	.said {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		align-items: stretch;
	}

	.actions {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
		margin-block-start: var(--space-4);
	}
</style>
