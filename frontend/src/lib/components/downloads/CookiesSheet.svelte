<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { untrack } from 'svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Popover from '$lib/components/common/Popover.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import TextArea from '$lib/components/common/TextArea.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import { dragBeganInside } from '$lib/components/common/drag-origin.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { faultIn, referenceAfter } from '$lib/api/fault';
	import { Connections, nameOf } from '$lib/settings-ui/connections-state.svelte';
	import SettingsSearch from '$lib/settings-ui/SettingsSearch.svelte';
	import { linkMarks } from '$lib/entity/entity-picture';
	import { imports } from '$lib/library/imports.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { UNREACHABLE } from '$lib/shell/unreachable';
	import {
		NEED_BADGE,
		readBack,
		readIsGood,
		saidAbout,
		siteMatches,
		STATE_WORD,
		type CookieRow,
		type CookiesRead
	} from './cookies';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		site?: string | null;
		retry?: string | null;
		onsaved?: (site: string) => void;
	}

	let { open = $bindable(false), site = null, retry = null, onsaved }: Props = $props();

	const cookies = new Connections();

	let adding = $state<string | null>(null);
	let pasted = $state('');
	let read = $state<CookiesRead | null>(null);
	let saving = $state(false);
	let dropping = $state(false);
	let said = $state<string | null>(null);
	let forgetting = $state<CookieRow | null>(null);
	let forgetOpen = $state(false);

	const SETTLE_MS = 400;
	let settling: ReturnType<typeof setTimeout> | null = null;
	let reading = 0;

	$effect(() => {
		if (!open) return;
		const asked = site;
		untrack(() => {
			void cookies.load();
			adding = asked;
			pasted = '';
			unread();
			said = null;
			searched = '';
			narrowed = false;
		});
	});

	const name = $derived(adding ? nameOf(adding, cookies.sites) : '');

	let searched = $state('');

	let narrowed = $state(false);

	const shown = $derived(
		cookies.rows
			.map((entry) => {
				const known = cookies.sites.find((one) => one.key === entry.row.site);
				return {
					...entry,
					hosts: known?.hosts ?? [],
					need: known ? NEED_BADGE[known.cookies] : null,
					why: known?.cookies_why ?? null
				};
			})
			.filter((entry) => siteMatches(searched, entry.name, entry.hosts))
			.filter((entry) => !onlyWanting || wants(entry.row))
	);

	function marksFor(siteName: string, hosts: readonly string[]): string[] {
		return hosts.length > 0 ? linkMarks(`https://${hosts[0]}/`, siteName) : [];
	}

	const choices = $derived(
		[...cookies.sites]
			.map((one) => ({ value: one.key, label: one.name }))
			.sort((one, other) => one.label.localeCompare(other.label))
	);

	const wants = (row: CookieRow) =>
		row.state === 'expired' ||
		row.state === 'ending_soon' ||
		imports.sitesWaiting.some((one) => one.key === row.site);
	const wanting = $derived(cookies.rows.map((entry) => entry.row).filter(wants));
	const onlyWanting = $derived(narrowed && wanting.length > 1);
	const wantingSite = $derived(wanting.length === 1 ? nameOf(wanting[0].site, cookies.sites) : '');
	const wantingWords = $derived(
		wanting.length !== 1
			? `${counted(wanting.length)} Sites need new cookies.`
			: wanting[0].state === 'expired'
				? `The ${wantingSite} cookies expired.`
				: wanting[0].state === 'ending_soon'
					? `The ${wantingSite} cookies expire soon.`
					: `${wantingSite} needs cookies before its downloads can start.`
	);

	function tone(state: CookieRow['state']): 'done' | 'queued' | 'blocked' | 'failed' {
		if (state === 'saved') return 'done';
		if (state === 'none') return 'queued';
		return state === 'ending_soon' ? 'blocked' : 'failed';
	}

	function back() {
		adding = null;
		pasted = '';
		unread();
		cookies.saveError = undefined;
	}

	function openForm(key: string) {
		adding = key;
		pasted = '';
		unread();
		said = null;
	}

	function unread() {
		reading += 1;
		read = null;
	}

	async function reread() {
		const value = pasted.trim();
		unread();
		if (!value || !adding) return;
		const mine = reading;
		const answer = await cookies.preview(adding, value);
		if (mine === reading) read = answer;
	}

	function typed() {
		unread();
		if (settling) clearTimeout(settling);
		settling = setTimeout(() => void reread(), SETTLE_MS);
	}

	async function take(file: File | null | undefined) {
		if (!file) return;
		const wanted = adding;
		const held = await file.text();
		if (adding !== wanted) return;
		pasted = held;
		await reread();
	}

	function dragged(event: DragEvent) {
		if (dragBeganInside()) return;
		event.preventDefault();
		dropping = true;
	}

	async function dropped(event: DragEvent) {
		dropping = false;
		if (dragBeganInside()) return;
		event.preventDefault();
		await take(event.dataTransfer?.files?.[0]);
	}

	async function save() {
		if (!adding || !read || !readIsGood(read)) return;
		saving = true;
		const kept = adding;
		const waiting = retry;
		const stillHere = () => open && adding === kept;
		try {
			const refusal = await cookies.save(kept, pasted.trim());
			if (refusal) {
				if (stillHere()) return;
				cookies.saveError = undefined;
				toasts.show(refusal, { tone: 'error' });
				return;
			}
			const stopped = waiting ? await startAgain(waiting) : null;
			onsaved?.(kept);
			if (stopped === null) {
				if (stillHere()) open = false;
				return;
			}
			if (!open) {
				toasts.show(stopped.words, { tone: 'error', partFailure: stopped.failure });
				return;
			}
			if (adding === kept) back();
			said = stopped.words + referenceAfter(stopped.words, stopped.failure);
		} finally {
			saving = false;
		}
	}

	async function startAgain(id: string): Promise<{ words: string; failure: unknown } | null> {
		try {
			await api.post(`/downloads/${id}/retry`);
			return null;
		} catch (error) {
			const words = "Sift saved your cookies, but couldn't start the download again.";
			if (faultIn(error)) return { words, failure: error };
			const why = error instanceof ApiError ? (error.detail ?? error.message) : UNREACHABLE;
			return { words: `${words} ${why}`, failure: error };
		}
	}

	async function check(row: CookieRow) {
		said = null;
		const answer = await cookies.check(row.id);
		said = answer.said;
	}

	function askToForget(row: CookieRow) {
		forgetting = row;
		forgetOpen = true;
	}

	async function forget() {
		if (!forgetting) return;
		said = null;
		const refusal = await cookies.remove(forgetting);
		if (refusal) said = `Sift couldn't delete the saved cookies. ${refusal}`;
	}
</script>

<Modal
	bind:open
	title="Cookies"
	description="Add cookies so Sift can download from Sites that need them. Sift encrypts the cookies with your password."
	sheetClass="cookies-sheet"
	onback={adding === null ? undefined : back}
>
	{#snippet children()}
		<Problem message={cookies.problem} />

		{#if adding === null}
			{#if said}
				<p class="said" role="status">{said}</p>
			{/if}

			{#if cookies.loaded && cookies.rows.length === 0}
				<Empty scope="page" icon="lock" title="No Sites to show">
					Sift couldn't find its list of Sites
				</Empty>
			{:else}
				<div class="find">
					<SettingsSearch bind:typed={searched} label="Search Sites" />
				</div>

				{#if shown.length === 0}
					<Empty icon="search" scope="block">No matching Sites.</Empty>
				{/if}

				<ul class="sites" aria-label="Sites and their cookies">
					{#each shown as entry (entry.row.site)}
						{@const marks = marksFor(entry.name, entry.hosts)}
						<li class="site">
							<span class="mark">
								<Avatar
									src={marks[0] ?? null}
									instead={marks[1] ?? null}
									name={entry.name}
									mark
									bare
									lazy
								/>
							</span>

							<span class="who">{entry.name}</span>

							<span>
								{#if entry.row.state === 'none' && entry.need}
									<Badge state={entry.need.state} icon={entry.need.icon} label={entry.need.label} />
								{:else}
									<Badge state={tone(entry.row.state)} label={STATE_WORD[entry.row.state]} />
								{/if}
							</span>

							<span class="about">
								{#if entry.why}
									<span class="need">{entry.why}</span>
								{/if}
								{#if entry.row.state !== 'none'}
									<span class="small">{saidAbout(entry.row, Date.now() / 1000, entry.name)}</span>
								{/if}
							</span>

							<span class="verbs">
								{#if entry.row.state === 'none'}
									<Button
										tone="secondary"
										icon="cookie"
										onclick={() => openForm(entry.row.site)}
										aria-label="Add cookies for {entry.name}"
									>
										Add cookies
									</Button>
								{:else}
									<Button
										tone="ghost"
										disabled={momentary(cookies.busy)}
										onclick={() => void check(entry.row)}
										aria-label="Test the {entry.name} cookies"
									>
										Test
									</Button>
									<Button
										tone="secondary"
										onclick={() => openForm(entry.row.site)}
										aria-label="Replace the {entry.name} cookies"
									>
										Replace
									</Button>
									<MenuButton label="More for {entry.name}">
										<ContextMenuItem
											label="Delete"
											icon="delete"
											destructive
											onselect={() => askToForget(entry.row)}
										/>
									</MenuButton>
								{/if}
							</span>
						</li>
					{/each}
				</ul>
			{/if}
		{:else}
			<SectionHeading level={3}>
				{adding === '' ? 'Add cookies' : `Add cookies for ${name}`}
			</SectionHeading>

			{#if adding === ''}
				<Field label="Site" help="Choose which Site these cookies are for.">
					{#snippet control({ id, describedBy })}
						<Select
							{id}
							{describedBy}
							value={adding ?? ''}
							options={choices}
							placeholder="Choose a Site"
							onValueChange={(value) => openForm(value)}
						/>
					{/snippet}
				</Field>
			{:else}
				<!-- svelte-ignore a11y_no_static_element_interactions -->
				<div
					class="drop"
					class:over={dropping}
					ondragover={dragged}
					ondragleave={() => (dropping = false)}
					ondrop={(event) => void dropped(event)}
				>
					<Icon name="upload" size={28} />
					<p class="ask">Drop the cookies file here, or paste its contents</p>
					<p class="small">
						Export the cookies file using a browser extension while you're signed in to {name}.
					</p>
					<ChooseFile
						icon="upload"
						accept=".txt,.json,text/plain,application/json"
						label="Choose a cookies file"
						onchoose={(file: File) => void take(file)}
					>
						Choose a file
					</ChooseFile>
				</div>

				<Field
					label="Paste the cookies file"
					hideLabel
					error={cookies.saveError}
					help="Paste the whole cookies file without changing it, or the name=value pairs from your browser's developer tools."
				>
					{#snippet control({ id, describedBy, invalid })}
						<div class="paste">
							<TextArea
								{id}
								{invalid}
								{describedBy}
								bind:value={pasted}
								oninput={typed}
								autocomplete="off"
								spellcheck="false"
								placeholder={'# Netscape HTTP Cookie File \u2026'}
								rows={3}
							/>
						</div>
					{/snippet}
				</Field>

				{#if read}
					<p class="readback" role="status">
						<span aria-hidden="true">
							<Badge
								state={readIsGood(read) ? 'done' : 'failed'}
								label={readIsGood(read) ? 'Read' : "This isn't a cookies file"}
								wordless
							/>
						</span>
						{readBack(read, name)}
					</p>
				{/if}

				<Popover label="Show how to get a cookies file" side="bottom" align="start">
					{#snippet trigger({ props })}
						<Button {...props} tone="ghost" type="button">Show how to get a cookies file</Button>
					{/snippet}
					<ol class="steps">
						<li>Open {name} in your browser and check that you're signed in.</li>
						<li>
							Open a cookie export extension, such as Get cookies.txt LOCALLY, and export the
							cookies for {name}.
						</li>
						<li>Drop the exported file here, or paste its contents.</li>
					</ol>
				</Popover>
			{/if}
		{/if}
	{/snippet}

	{#snippet footer({ Cancel })}
		{#if adding === null}
			{#if wanting.length > 0}
				<Note tone="caution">
					{wantingWords}
				</Note>
				{#if wanting.length > 1}
					<Button
						tone="link"
						onclick={() => {
							narrowed = !narrowed;
							searched = '';
						}}
					>
						{onlyWanting ? 'Show every Site' : 'Show which'}
					</Button>
				{/if}
			{/if}
			<Cancel class="cancel">Done</Cancel>
		{:else}
			<Button tone="secondary" onclick={back}>Cancel</Button>
			<Hint
				onlyWhy
				heading={retry ? 'Save and try the download again' : 'Save cookies'}
				sentence={read === null ? GREYED.noCookies : readIsGood(read) ? '' : GREYED.badCookies}
			>
				<Button
					tone="primary"
					icon="save"
					disabled={saving || cookies.busy || read === null || !readIsGood(read)}
					onclick={() => void save()}
				>
					{retry ? 'Save and try the download again' : 'Save cookies'}
				</Button>
			</Hint>
		{/if}
	{/snippet}
</Modal>

<ConfirmDialog
	bind:open={forgetOpen}
	title={forgetting
		? `Delete the ${nameOf(forgetting.site, cookies.sites)} cookies?`
		: 'Delete these cookies?'}
	consequence="Downloads that need these cookies wait until you add new ones. This doesn't delete files you already downloaded."
	confirmLabel="Delete"
	destructive={true}
	onconfirm={() => void forget()}
/>

<style>
	:global(.cookies-sheet) {
		--sheet-inline: 52rem;
	}

	.find {
		margin-block-end: var(--space-3);
	}

	.sites {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: auto max-content max-content minmax(0, 1fr) max-content;
		column-gap: var(--space-3);
	}

	.site {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		align-items: center;
		padding-block: var(--space-2);
		border-block-end: 1px solid var(--sift-line);
	}

	.site:last-child {
		border-block-end: 0;
	}

	.mark {
		display: block;
		inline-size: var(--space-5);
		block-size: var(--space-5);
		border-radius: var(--radius-sm);
	}

	.who {
		color: var(--sift-ink);
		font: var(--text-body);
		white-space: nowrap;
	}

	.about {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.need {
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.small {
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.verbs {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	.said,
	.readback {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.drop {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-5);
		border: 1px dashed var(--sift-line);
		border-radius: var(--radius-md);
		color: var(--sift-ink-3);
		text-align: center;
		transition: background-color var(--dur-instant) var(--ease);
	}

	.drop.over {
		background: var(--sift-surface-3);
	}

	.ask {
		margin: 0;
		color: var(--sift-ink);
		font: var(--text-body);
	}

	.paste {
		margin-block-start: var(--space-3);
	}

	.paste :global(.text-area) {
		font: var(--text-body-sm);
	}

	.steps {
		margin: 0;
		padding-inline-start: var(--space-5);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}
</style>
