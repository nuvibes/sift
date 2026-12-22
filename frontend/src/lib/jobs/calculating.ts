/*
 * What Time left says while a pass is still working out its time: Calculating, and what it waits
 * for where the server says. Never a clock: when a rate is quoted is the work's, and a clock that
 * ran out with no figure after it was a promise the work did not keep.
 */

/** The server's word for a time still being worked out (`kernel/jobs/time_left.py` `MEASURING`). */
export const MEASURING = 'Measuring.';

/** What the time column says for it: some of the run's files have finished, no rate is quoted. */
export const CALCULATING = 'Calculating';

/** The server's words while it counts what each pass has left, the first time after a start
 * (`slices/media_jobs/activity_families.py` `CALCULATING_THE_COUNT`): no count is known yet. */
export const COUNTING_THE_LIBRARY = 'Calculating: counting the files in your library';

/** While nothing has finished yet (`slices/media_jobs/pooled.py` `FIRST_FILES`). */
export const CALCULATING_FIRST_FILES = 'Calculating: waiting for the first files to finish';
