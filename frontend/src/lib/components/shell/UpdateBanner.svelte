<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing of its own; the Notice it offers is drawn there.
	 *
	 * The two Notices the update check answers: a newer Sift exists, and this one was updated.
	 *
	 * A newer Sift is one sentence and the way to the section that explains what to do; closing it
	 * is per version, so the next release brings it back on its own. An update is said once per
	 * version: the first version an account sees is only noted, so a new library hears nothing.
	 *
	 * Nothing is offered unless there is genuinely something to say: a check that failed, a version
	 * that is current, or an installation with no outbound network offer nothing.
	 */
	import { onMount } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { markSeen, seenFor } from '$lib/shell/interface-state.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { updates } from '$lib/shell/updates.svelte';
	import { notices } from '$lib/tips/notices.svelte';
	import { NOTICE_WORDS } from '$lib/tips/notice-words';

	onMount(() => {
		// Only an admin can act on this, and only an admin is allowed to ask.
		if (session.isAdmin) void updates.load();
	});

	$effect(() => {
		const latest = updates.state?.latest_version;
		if (!session.isAdmin || !updates.shouldNotify || !latest) {
			notices.withdraw('notice.new_version');
			return;
		}
		const words = NOTICE_WORDS.newVersion;
		void notices.offer({
			id: 'notice.new_version',
			occasion: latest,
			badge: words.badge(latest),
			tone: 'new',
			sentence: words.sentence(latest),
			action: words.action,
			onaction: () => openSettings('updates', 'updates.version'),
			onclose: () => void updates.dismiss()
		});
	});

	$effect(() => {
		const current = updates.state?.current_version;
		if (!session.isAdmin || !current) return;
		void sayUpdated(current);
	});

	async function sayUpdated(current: string): Promise<void> {
		let seen: string | null;
		try {
			seen = await seenFor('notice.updated');
		} catch {
			return;
		}
		if (seen === null) {
			markSeen('notice.updated', current);
			return;
		}
		const words = NOTICE_WORDS.updated;
		void notices.offer({
			id: 'notice.updated',
			occasion: current,
			badge: words.badge(current),
			tone: 'new',
			sentence: words.sentence(current),
			action: words.action,
			onaction: () => openSettings('updates', 'notes-heading')
		});
	}
</script>
