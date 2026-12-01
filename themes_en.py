"""English public suggestions: four generous and four uncomfortable dilemmas per theme."""

THEMES_EN = {
    'actualite': ('News', [
        "Should a newspaper put its correction on the front page if the mistake took up only three lines?",
        "Would you take down a photo at the subject's request if the photo is bringing in donations?",
        "Should a station delay its next bulletin to translate an emergency alert into more languages?",
        "Would you warn people about an uncertain danger or wait until the warning might come too late?",
    ], [
        "Would you use an unflattering photo on the front page if it sells but misrepresents the speech?",
        "Should a broadcaster book two bitter rivals when their feud is the only thing keeping a show alive?",
        "Would you sit on good news until Sunday to keep a struggling newspaper afloat?",
        "Would you let a rumor ruin an innocent person if clearing their name exposed a state secret?",
    ]),
    'amour': ('Love', [
        "Would you admit before the wedding that you don't want children, even if it ends the relationship?",
        "Would you return a sealed letter unread if it could settle your doubts about your partner?",
        "Would you turn down an expensive gift if you knew your partner had gone without to pay for it?",
        "Should partners split the rent by income if paying half would leave one with almost nothing?",
    ], [
        "Would you make your partner announce the breakup so your friends wouldn't blame you?",
        "Would you keep a souvenir you don't care about just to deny your ex a happy memory?",
        "Would you fake a shared passion if it were the only way to get a second date?",
        "Would you stay with someone out of guilt if you wanted to leave before they got sick?",
    ]),
    'travail': ('Work', [
        "Would you own up to a mistake in front of a client if only the intern had noticed it?",
        "Would you train your replacement well if the job was taken from you against your will?",
        "Would you give up your vacation slot for a coworker who hasn't seen their child in a year?",
        "Would you give an apprentice a second chance if it meant missing the delivery deadline?",
    ], [
        "Would you take all the credit if naming the team might cost you a promotion?",
        "Would you keep a shortcut to yourself if sharing it could make your job redundant?",
        "Would you give the worst task to the colleague least likely to say no just to get it done?",
        "Would you lay off ten people if it were the only way to save the rest of your team?",
    ]),
    'argent': ('Money', [
        "Would you repay a debt nobody can prove if you needed that money for rent?",
        "Would you tell a seller their old book is valuable if you could no longer afford it afterward?",
        "Would you spend your emergency savings to keep a neighbor from losing their home?",
        "Would you turn down an inheritance you need if accepting it meant overlooking how it was made?",
    ], [
        "Would you let a friend keep paying for dinner if you knew they were going into debt to do it?",
        "Would you take money from the person who ruined your family if that's what it took to start over?",
        "Would you sell a keepsake to a stranger if your friends couldn't match the price and you needed it?",
        "Would you remind a friend how much their gift cost if guilt was the only way to get their help?",
    ]),
    'mort': ('Death', [
        "Would you tell your child you're dying if the truth also took away their hope of recovery?",
        "Should you honor someone's refusal of treatment if it means their family has less time to say goodbye?",
        "Would you hear a stranger's story about your late father if it could spoil your best memory of him?",
        "Would you stay with a dying relative if the vigil meant missing a milestone in your child's life?",
    ], [
        "Would you lie to someone who is dying if the truth would spoil their last hours?",
        "Would you let someone die alone if they asked you to leave and you knew you'd regret going?",
        "Would you honor a patient's written wishes if their family begged you to keep life support going?",
        "Would you leave your sibling to break the news of your father's death because you couldn't face it?",
    ]),
    'famille': ('Family', [
        "Would you stay in an unhappy marriage if leaving meant your child saw each parent less often?",
        "Would you correct a cherished family story if it meant admitting your cousin was treated unfairly?",
        "Would you keep a promise to your nephew if your own child needed you that same evening?",
        "Would you tell a child a family secret if keeping it meant letting someone else take the blame?",
    ], [
        "Would you report a parent if staying silent were the only way to keep the family together?",
        "Would you stop caring for an ill parent if it were the only way to get your life back?",
        "Would you cut off a relative who hurt you if refusing contact was the only way to get an apology?",
        "Would you leave the family cabin only to the children who visited, even if the others lived far away?",
    ]),
    'justice': ('Justice', [
        "Would you break an unjust law if the penalty would fall on people who depend on you?",
        "Would you choose restitution over punishment if the person harmed wanted the offender jailed?",
        "Would you testify truthfully if doing so cleared a stranger and convicted your closest friend?",
        "Should a judge hear a witness in private if the defendant then can't challenge part of the account?",
    ], [
        "Would you obey an unjust law because breaking it would cost your family its only protection?",
        "Would you clear every suspect if the only way to punish the guilty also condemned an innocent person?",
        "Would you ignore the next foul to make up for a call that unfairly cost the other team a point?",
        "Would you take the case you can win if it buys time for your clinic but leaves a worse wrong untouched?",
    ]),
    'liberte': ('Freedom', [
        "Would you lend someone your car if they needed it to move away and you wanted them to stay?",
        "Would you let your child quit the choir the day before a concert if everyone else was relying on them?",
        "Would you release a friend from a promise so they could study, even if it left you stranded?",
        "Would you respect someone's wish not to know their origins if the truth could answer your own questions?",
    ], [
        "Would you leave your departure date open if it gave you freedom but kept someone else from making plans?",
        "Would you withhold an option from a friend if you knew they'd choose it and probably regret it?",
        "Would you leave someone you love if staying meant letting them monitor everything you did?",
        "Would you lie to defend a freedom you no longer use if telling the truth could cost others theirs?",
    ]),
    'pouvoir': ('Power', [
        "Would you give your last minute of speaking time to your only opponent if you couldn't reply afterward?",
        "Would you call a new election after breaking your main promise if you thought you'd lose?",
        "Would you let the intern run a meeting they know best if it showed the board how little you knew?",
        "Would you back the person who exposed your error if it cost you the support of your own allies?",
    ], [
        "Would you let your team vote only on details if a vote on the whole plan would sink it?",
        "Would you choose a loyal deputy over someone more capable who might take your job?",
        "Would you let a feud grow between two rivals if ending it meant losing your grip on power?",
        "Would you keep a meeting going until dissenters left if it were the only way to pass your plan?",
    ]),
    'technique': ('Technology', [
        "Should a station keep a staffed ticket window if it has to cut services to pay for it?",
        "Would you delay a game to add audio clues if the delay could put the studio out of business?",
        "Would you flag an uncertain translation if it slowed an urgent exchange but might prevent a mistake?",
        "Would you keep an old file format working if it meant less time fixing problems for current users?",
    ], [
        "Would you have a bot apologize for you if it kept the peace but let you avoid taking responsibility?",
        "Would you mute rare warnings if they were undermining trust in an otherwise reliable tool?",
        "Would you let an algorithm make a fairer decision if it meant nobody could be held accountable?",
        "Would you hide that a machine made a decision if people would reject it on that fact alone?",
    ]),
    'ecologie': ('Ecology', [
        "Would you restore a riverbank for wildlife if it meant losing the village's only beach?",
        "Would you accept a wind turbine outside your window rather than ask the next village to take it?",
        "Would you turn off the church floodlights for the bats if it left the square unlit at night?",
        "Would you restore a wetland if it meant your club lost the only field it could afford?",
    ], [
        "Would you cut local jobs to hit a climate target if the workers had nowhere else to go?",
        "Would you let paying customers have the only shade in a square if their fees paid for the trees?",
        "Would you keep flying if your donations did more good elsewhere but didn't undo the emissions?",
        "Would you exaggerate the climate risk if the accurate figures weren't enough to make people act?",
    ]),
}
