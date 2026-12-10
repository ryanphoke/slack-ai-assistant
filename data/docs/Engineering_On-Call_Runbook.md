# Engineering On-Call Runbook

How on-call works for the Brightwater Labs engineering team: the rotation, what to do when you are paged, and how incidents are run and reviewed.

## The Rotation

### Schedule

Each on-call shift lasts one week, from Monday 10:00 to the following Monday 10:00 in the primary's time zone. Every rotation has a primary and a secondary engineer. Engineers join the rotation after their first 60 days.

### Compensation

On-call engineers receive a flat stipend of $500 for each week as primary and $250 for each week as secondary. If you are paged outside working hours, you can take the same number of hours off during the following week.

### Swapping Shifts

Swap shifts directly with a teammate and update the schedule in the paging tool yourself. Post the swap in #eng-oncall so the team knows who to contact.

## When You Are Paged

### Response Times

Acknowledge a page within 5 minutes. If the primary does not acknowledge within 5 minutes, the page escalates to the secondary, and after another 10 minutes to the engineering manager on duty.

### First Steps

1. Acknowledge the page in the paging tool.
2. Open the service dashboard linked in the alert and check whether customers are affected.
3. If customers are affected, declare an incident in #incidents with the /incident command.
4. Post a short status update in the incident channel at least every 30 minutes until the incident is resolved.

## Incident Severity

- **SEV1**: the product is down or customer data is at risk. Page the secondary and the engineering manager immediately. Customer Support posts a status page update within 15 minutes.
- **SEV2**: a major feature is broken for many customers, with no workaround.
- **SEV3**: a minor feature is broken, or there is a workaround. Fix it during working hours.

## After an Incident

### Postmortems

Every SEV1 and SEV2 incident needs a written postmortem within 5 working days. Use the postmortem template in the engineering wiki. Postmortems are blameless: they focus on what in our systems and processes allowed the problem, not on who made a mistake.

### Follow-Up Actions

Each postmortem lists follow-up actions with an owner and a due date. Actions from SEV1 incidents are prioritized above all feature work.

## Deploys and Change Freezes

Production deploys are not allowed on Fridays after 14:00 or during the Winter Break, except to fix an incident. Every deploy must pass CI and have one approving code review.
