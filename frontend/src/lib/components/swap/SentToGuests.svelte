<script lang="ts">
	/* NOT ON THE GALLERY: it reads this library's own record of what each guest was sent. */
	/*
	 * For an admin, under Requests: each guest who was sent files in a swap opened for a request of
	 * theirs, with how many files and when last, and the files themselves under Show each. A swap
	 * an admin started by hand names no guest, so it is not here.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { Fold, Panel, Problem, SectionHeading, ShowMore } from '$lib/components/common';
	import { whenText } from '$lib/components/common/history';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { followSettingsLink } from '$lib/settings-ui/settings-link';
	import {
		guestsSent,
		REQUEST_WORDS,
		REQUESTS_A_PAGE,
		sentToGuest,
		USERS_HREF,
		type GuestSent,
		type RequestPage
	} from '$lib/swap/requests';
	import SentFiles from './SentFiles.svelte';

	let guests = $state<RequestPage<GuestSent> | null>(null);
	let problem = $state<string | null>(null);
	let now = $state(Date.now() / 1000);
	const listed = new FirstFew(() => guests?.total ?? 0, {
		held: () => guests?.items.length ?? 0,
		fetch: () => read((guests?.items.length ?? 0) + REQUESTS_A_PAGE)
	});

	async function read(wanted = guests?.items.length ?? 0): Promise<void> {
		try {
			now = Date.now() / 1000;
			guests = await guestsSent(wanted);
			problem = null;
		} catch (error) {
			problem = faultOr(error, REQUEST_WORDS.guestsFailed);
		}
	}
	onMount(() => void read());
	/* A swap that ends writes down what it sent, and ends with its task. */
	whenChanged(jobChanges, () => void read());
</script>

{#if problem || (guests && guests.total > 0)}
	<section class="sent">
		<SectionHeading id="sent-to-guests">{REQUEST_WORDS.sentTitle}</SectionHeading>
		<p class="note">{REQUEST_WORDS.sentWhy}</p>
		<Problem message={problem} />
		{#if guests}
			<ul class="list">
				{#each listed.of(guests.items) as guest (guest.guest_id)}
					<li>
						<Panel label={guest.guest_name} gap="sm">
							<p class="what">
								<a
									class="who"
									href={USERS_HREF}
									onclick={(event) => followSettingsLink(event, USERS_HREF)}
								>
									{guest.guest_name}
								</a>
								{REQUEST_WORDS.sentTo(guest.files, guest.requests)}
							</p>
							<p class="note">{REQUEST_WORDS.sentLast(whenText(guest.newest, now))}</p>
							<Fold summary={REQUEST_WORDS.sentEach}>
								<SentFiles
									total={guest.files}
									read={(offset) => sentToGuest(guest.guest_id, offset)}
									{now}
								/>
							</Fold>
						</Panel>
					</li>
				{/each}
			</ul>
			<ShowMore of={listed} noun="guests" />
		{/if}
	</section>
{/if}

<style>
	.sent {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.list {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--reading-measure)), 1fr));
		align-items: start;
		gap: var(--space-4);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.what,
	.note {
		margin: 0;
	}

	.what {
		overflow-wrap: anywhere;
		color: var(--sift-ink);
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.who {
		border-radius: var(--radius-sm);
		color: var(--sift-accent-text);
		text-decoration: none;
		text-underline-offset: 2px;
	}

	.who:hover,
	.who:focus-visible {
		text-decoration: underline;
	}
</style>
