"""Reading what a broker wrote back: what the excuse means, and what to answer."""

import json
import re

from . import addresses, clock, errors, formcheck, inbound, laws, outbound, person, records, registry, storage, telecom, templates, tracker


# A listing can disappear while the broker still keeps the data (issue 157).
SUPPRESSION = (r'\b(?:your (?:personal )?(?:data|information|listing|record|profile) (?:has been|was|is now) blocked from (?:future |further )?sharing'
               r'|(?:has|have) (?:now |since |already )?been (?:successfully )?(?:suppressed|opted[- ]out)'
               r'|(?:was|were|is now|are now) (?:suppressed|opted[- ]out)'
               r"|we(?: have|['’]ve)? (?:now |already )?(?:suppressed|opted you out)"
               r'|(?:opt[- ]?out|do[- ]not[- ](?:sell|share)) request (?:has been|was) (?:processed|completed)'
               r'|we (?:have )?(?:processed|completed) your do[- ]not[- ](?:sell|share) request'
               r'|request types? (?:that )?we (?:have )?(?:processed|completed|fulfilled): (?:1[.)] )?do not (?:sell|share) my personal information(?= *(?:[.!;]|$))'
               r'|successfully opted[- ]out|(?:^|(?<=[.!;] ))(?:your )?opt[- ]?out (?:is |was )?(?:successful|completed?|success)(?=[.!;]|$)'
               # On their suppression list, said as done: "it has been added to our suppression list", "we've added this email
               # address to our suppression list", "is suppressed in our datasets". "Will be added" and "if you are added" have
               # not happened.
               r'|(?:has|have) (?:now |already )?been added to (?:our|the|its|their) (?:internal |global |permanent )?(?:suppression|opt[- ]?out) list'
               r"|(?:we(?: have|['’]ve)?|and(?: have)?) (?:now |also )?added (?:you|your|this|the|them|their)\b[^.!?;]{0,60}? to (?:our|the|its) (?:internal |global |permanent )?(?:suppression|opt[- ]?out) list"
               r'|(?:is|are) suppressed (?:in|from) (?:our|its|their|all)\b)\b')

EXTRA_DETAILS = r'(?:additional|more|further) (?:information|details|identifiers)\b'
# More ways a broker asks for details, beside the rule below that reads "we need" and "please provide": a demand it
# misses is left for you to read, and "without additional information we are unable to locate your records" was read
# as nothing held, which closes the request.
MORE = r'(?:additional|more|further) (?:information|details|identifiers)'
GIVE = r'(?:provid(?:e|ing)|send(?:ing)?|suppl(?:y|ying)|submit(?:ting)?|giv(?:e|ing)|shar(?:e|ing)|forward(?:ing)?|furnish(?:ing)?|reply|respond|let us (?:have|know)|tell us|specify)'
# The words between who asks and what is asked for. "We need more time, and more information will follow" asks for nothing.
THEN = r'(?:(?!\b(?:time|days|weeks|hours)\b)[^.!?;,]){0,60}?'
ASKS_FOR_MORE = (
    # "Please supply further details", "could you let us have more details".
    r'\b(?:please|kindly|(?:could|can|would|will) you)\b[^.!?;]{0,40}?\b' + GIVE + r'\b[^.!?;]{0,60}?\b' + MORE + r'\b'
    # "You will need to provide more details", "once you send additional information".
    r'|\byou (?:(?:can|could|may|must|should|will|would|have to|need to|will need to|are (?:asked|required) to) )*' + GIVE + r'\b[^.!?;]{0,60}?\b' + MORE + r'\b'
    # Who asks comes first: "we still need some", "we must ask you for", "our team requires". "You may request more
    # information" asks the other way, so "request" and "ask" count only after "we".
    r'|\b(?:we|i)(?: (?:will|would|may|might|must|do|did|still|also|now|first|just|kindly|respectfully|are|were|have|had))*'
    r' (?:need(?:ed)?|requir(?:e|ed|ing)|request(?:ed|ing)?|ask(?:ed|ing)?)\b' + THEN + r'\b' + MORE + r'\b'
    r'|\b(?:needs|requires)\b' + THEN + r'\b' + MORE + r'\b'
    # In the passive: "further identifiers, such as a device ID, are required", "more information needed:".
    r'|\b' + MORE + r'\b[^.!?;]{0,60}?\b(?:(?:is|are|was|were|will be|would be|may be|remains?) (?:still |also |now )?(?:required|needed|necessary|requested)\b'
    r'|(?:required|needed|requested)(?= *(?:[.!?;:]|$)))'
    # "The additional information we requested", "more details from you", "without further information we cannot".
    r'|\b' + MORE + r' (?:(?:that )?we (?:have |had )?(?:requested|asked for|need|require)|from you)\b'
    r'|\bwithout (?:any |the |this |that |such )?' + MORE + r'\b'
    # "See the attached form for further details and reply with your date of birth" points to a page and then asks.
    r'|\b' + MORE + r'\b[^.!?;]{0,40}?\b(?:and|then) (?:please )?(?:reply|respond|send|provide|return)\b'
    # "Our request for additional information", but not yours.
    r'|(?<!\byour )\brequest for ' + MORE + r'\b')

# An acknowledgement can include instructions for filing the request elsewhere (#199, #224).
# Keep the action and its purpose together. A status page or an optional portal leaves a receipt alone.
FORM_REDIRECT = (
    r'\b(?<!not )only accepts? (?:privacy )?requests? submitted (?:via|through|using) (?:our|the|its) privacy (?:request )?form\b'
    r'|\b(?:this|the) (?:e-?mail address|mailbox|inbox) is not one of (?:our|the) (?:approved|designated) '
    r'(?:methods|channels) for (?:submitting )?(?:privacy|deletion|removal) requests\b'
    r'|\b(?:your (?:privacy )?request|(?:privacy|deletion|removal) requests?|requests? for (?:deletion|erasure|removal)) '
    r'(?:must|can only) (?:be (?:submitted|filed)|originate) (?:separately )?(?:through|via|using) (?:our|the) '
    r'(?:(?:self[- ]service |privacy )?(?:portal|request form)|self[- ]service options? on (?:our|the) website)\b'
    r'|\b(?:fastest|quickest|easiest) way to have your (?:privacy )?request processed is (?:through|via) '
    r'(?:our|the) (?:self[- ]service |privacy )?portal\b'
    r'|(?:^|(?<=[.!?] ))to be removed from our commercial dataset,? please visit\b'
    r'|^(?:please )?visit our privacy choices portal[.!]?$'
)
# Having data at all, not keeping or using it: see the rule for issue 199 below.
OWNS = r'(?:owns?|controls?|(?:has|have) access to|possess(?:es)?)'

# The local part of a mailbox meant for privacy requests, when a reply lists one per team.
PRIVACY_INBOX = r'(?:privacy|dpo|gdpr|ccpa|dsar|dsr|data[._-]?(?:protection|privacy|requests?)|opt-?out|removals?)[\w.+-]*@'
# What a broker's reply usually means. Checked in this order; the first match wins.
REPLY_RULES = [
    ('bounced', r'\b(?:undeliverable|delivery (?:status notification|has failed|failed|incomplete)|could ?n[o\']t be delivered|undelivered mail returned|failed permanently|host or domain name not found|address (?:not found|couldn\'?t be found)|mailbox (?:unavailable|not found|is full)|user unknown|no such (?:user|recipient|address)|recipient address rejected|mailer-daemon)\b'),
    # A deletion they state. "Processed" and "completed" say less and are read further down, after the demands.
    ('done', r'\b(?:has|have) (?:now |since |already )?been (?:deleted|removed|erased)\b|\b(?:we have|we\'ve) (?:now |since |already )?(?:deleted|removed|erased)\b|\bwe (?:deleted|removed|erased)\b|\b(?:was|were) (?:deleted|removed|erased)\b|\bsuccessfully (?:deleted|removed)\b|\byour (?:personal )?(?:information|data|records?) (?:has|have) been (?:successfully )?expunged\b'),
    ('use_form', r'\bto submit (?:a |your )?(?:data )?(?:deletion|privacy|removal) request,? (?:please )?click (?:on )?the following link\b'),
    ('click_link', r'\b(?:click|follow|open|use) (?:on )?(?:the|this) (?:following )?(?:link|button)\b|\bverification (?:link|code)\b|\b(?:verify|confirm) your e-?mail\b|\b(?:verify|confirm)\b[^.!?]{0,60}\b(?:link|button)\b'),
    # Issue 199: a reminder that the broker still needs a confirmation, with where to give it: "Please confirm within
    # the next 4 days: https://...". Read as a receipt, the request was left to expire.
    ('click_link', r'\bplease (?:confirm|verify)\b[^.!?]{0,80}(?:https?://|\blink\b|\bbutton\b)'),
    ('wants_id', r'\b(?:government[- ]issued|photo id|driver\'?s licen[cs]e|passport|identity document|proof of identity|copy of (?:your )?id|notari[sz]ed|power of attorney)\b'),
    ('wants_details', r'\b(?:(?:would you mind|could you|please|kindly)(?: please)? (?:provid(?:e|ing)(?: us with)?|send(?:ing)?(?: us)?|confirm(?:ing)?) (?:the |your )?|we (?:will )?(?:need|require) your )[^.!?;]{0,70}\b(?:post ?code|postal address)\b'),
    # The direction matters: "we need" and "you provide" ask for details. "You need" and "we provide" offer them.
    ('wants_details', r'(?:\b(?:we|i)(?: will|[\'’]ll)? (?:need|require|request)|\bwe are (?:requesting|asking for)'
                      r'|(?:^|(?<=[.!?;:,] )|\b(?:please|kindly|you(?: must| need to| have to)?) )(?:provide|send|give|share|submit|reply with|respond with))'
                      r' (?:us (?:with )?)?(?:a few |some |any |the following )?' + EXTRA_DETAILS
                      + r'|\b' + EXTRA_DETAILS + r' (?:is|are) (?:needed|required|necessary)\b'
                      + r'|\b(?:previous|prior|earlier) request for ' + EXTRA_DETAILS + r'[^.!?;]{0,60}\b(?:not|never) answered\b'
                      + r'|' + ASKS_FOR_MORE),
    # "Your request has not been processed due to lack of accurate postal information" waits for the details; it read as a
    # refusal, so the answer argued instead of giving them.
    ('wants_details', r'\b(?:insufficient|not (?:have )?(?:sufficient|enough)|(?:do|does) not have (?:sufficient|enough)) information\b'
                      r'|\b(?:due to|because of|owing to) (?:a |the )?lack of (?:accurate |sufficient |complete |valid |correct )?(?:postal |address |contact |identifying |personal )?(?:information|details)\b'
                      r'|\b(?:please (?:provide|reply with|send)|and reply with your)\b[^.!?]{0,80}\b(?:date of birth|address|phone|full name)\b'
                      r'|\bwe(?: will|[\'’]ll)? (?:need|require) (?:your|the|you to provide)\b[^.!?]{0,40}?\b(?:date of birth|address|phone|full name)\b'
                      r'|\b(?:need|have) to (?:gather|collect|obtain) (?:a few |some )?(?:extra|additional|more|further) details\b|\bplease (?:respond|reply) with the (?:following )?(?:information|details)\b'
                      # Issue 199: "please provide the information below that applies to your relationship with [company]".
                      r'|\bplease (?:provide|send|give)(?: us)? the (?:following (?:information|details)|(?:information|details) below)\b'),
    # A scoped search or one still in progress cannot settle the whole request.
    ('no_record', r'\b(?:we )?do not hold (?:you|your personal data) on our database(?= *(?:[.!?;]|$))'
                  r'|\b(?:do|does) not (?:have|hold) any (?:matching (?:records?|data|information)|personal (?:records?|data|information) (?:about|on|for|relating to) you)(?= *(?:[.!?;]|$))'
                  r'|\b(?:am|was|been) unable to (?:locate|find) any (?:matching )?(?:personal )?(?:records?|data|information)\b(?: to erase| (?:matching|relating to) (?:your details|the details provided))?(?= *(?:[.!?;]|$))'
                  r'|\bno evidence of (?:pii|personal data) (?:data )?processing based on the information supplied\b'),
    ('done', r'\b(?:this|your request) (?:was|has been) actioned(?: on \d[\d/.-]*)?(?= *(?:[.!?;]|$))'),
    # Nothing held is about you, not about your request: "no record of the consumer request you sent", "no information
    # about your request yet" and "did not identify any records yet" leave the request open.
    # The search is theirs: "your email did not identify any personal data we could match" is a refusal.
    ('no_record', r'\b(?:found no|did not (?:locate|find)|(?:were|are|was|is|am) unable to (?:locate|find)|could not (?:find|locate)|no records? (?:matching|found|were found|was found))\b[^.!?]{0,120}\b(?:records?|information|data|match)|\b(?:have|has|hold|holds) no (?:personal )?(?:records?|data|information)\b|\b(?:provided|returned|produced) no (?:results|matches)\b|\bnot (?:found|located) (?:in|on|within) our (?:systems?|records|databases?|files|platforms?|(?:web)?sites?|services?)\b|\bnothing (?:matched|was found)\b|\b(?:(?:do|does) not|don[\'’]?t|doesn[\'’]?t) (?:have|hold) (?:any )?(?:of your )?(?:records?|data|(?:personal )?information)\b[^.!?]{0,60}\b(?:about|on|for|matching|associated)\b(?!\s+(?:your|the|this|that) (?:request|enquiry|inquiry|ticket)\b)(?![^.!?]*\byet\b)'
                  # "... any personal data relating to you (in its database)", or "matching the identifiers you provided (email
                  # address)", and the sentence ends: not "for longer than needed", "other than ..." or "in our marketing database".
                  r'|\b(?:do|does) not (?:currently )?(?:have|hold|store|possess) any (?:personal )?(?:data|information|records?) (?:matching|associated with|relating to|concerning|about) (?:you|the (?:identifiers|details|information|name|e-?mail address(?:es)?) you (?:provided|gave|sent|supplied))'
                  r'(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files)| under (?:these|those|the (?:provided|given)) (?:identifiers|details))?(?: \([^().!?]{1,40}\))?(?= *(?:[.!?;]|$))'
                  # "We do not hold any of your data", and "the information mentioned in your message cannot be found in our database".
                  # What cannot be found is what you gave them, and the sentence ends there: "information about your request cannot be
                  # found" is about the letter, and "... in our database, so we cannot verify you" goes on to say something else.
                  r'|\bwe do not (?:have|hold|store) any of your (?:personal )?(?:data|information|records?)(?: (?:in|on|within) our (?:systems?|records|databases?|files))?(?= *(?:[.!;]|$))'
                  r'|\b(?:your e-?mail address(?:es)?|the (?:information|data|details|identifiers?) (?:that )?'
                  r'(?:you (?:have )?(?:provided|gave|given|sent|supplied|mentioned)|(?:mentioned|provided|given|contained|included|listed) in your (?:message|e-?mail|letter|request)))'
                  r' (?:can ?not|can[\'’]?t|could not|couldn[\'’]?t) be (?:found|located) (?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!;]|$))'
                  r'|\b(?:do|does) not (?:have|hold|store) any (?:personal )?data(?: records?)? in this (?:regard|respect)\b(?![^.!?]*\byet\b)'
                  r'|\b(?:do|does) not (?:have|hold) (?:a|any) record of (?:the |this )?(?:consumer|individual|person|data subject)\b(?![\'’]|\s+requests?\b)'
                  r'|\b(?:we|i|our [\w-]+) did not identify any (?:personal )?(?:data|information|records?)\b(?!\s+yet\b)'
                  r'|\b(?:do|does|did) not contain (?:any )?(?:personal )?(?:data|information|records?) (?:attached to|matching|associated with|linked to|connected to)\b'
                  # Only your address, name or data "does not exist": a reference number or a mailbox that does not exist says nothing
                  # about what they hold. "We don't see any account" is left out: a listing needs no account, and "no account, so we
                  # cannot verify you" is a refusal. "If you don't see any records about you" asks you to look; it says nothing is held.
                  r'|\b(?:e-?mail(?: address)?|address|name|data|information|details|records?|profile)\b[^.!?]{0,60}?\b(?:does|do) not exist in our (?:systems?|records|databases?|files)\b'
                  r'|(?<!\bif you )(?<!\bif we )\b(?:do not|don[\'’]?t|did not|didn[\'’]?t) (?:see|find|locate) any (?:records?|data|information|profiles?)\b'),
    # Issue 199: "No data found based on the identifiers you provided", with the noun first. Only a finished search that
    # names what was searched for: "no data was found yet" is set aside above, and bare "no data" may be about the letter.
    ('no_record', r'\bno (?:personal )?(?:data|information|records?) (?:was |were )?(?:found|located|identified)(?: (?:in|on|within) (?:our|its|their) (?:systems?|records|databases?|files))? (?:based on|for|matching|associated with) (?:the |your )?(?:identifiers|details|information|name|e-?mail address(?:es)?|data) (?:you )?(?:provided|gave|supplied|sent)\b'),
    # Issue 199: "[Company] does not maintain any report related to you or that includes your personal information", and
    # "we do not have a name-based consumer record that can be located, deleted, or placed on a permanent suppression list
    # using the personal identifiers provided in your request". A report or record about you, to the end of the sentence, or
    # one that cannot be found with what you gave them: "we do not maintain any records of your request" is about the
    # letter, "any report related to you for longer than 30 days" still keeps one, and a search "yet" or "so far" goes on.
    ('no_record', r'\b(?:do|does) not (?:currently )?(?:maintain|keep|have|hold) any (?:consumer )?(?:reports?|records?|files?|profiles?) (?:related to|relating to|about|on|concerning) you'
                  r'(?: or (?:that )?(?:includes?|contains?) (?:any of )?your (?:personal )?(?:data|information))?(?= *(?:[.!?;]|$))'
                  r'|\b(?:do|does) not (?![^.!?;]{0,300}?\b(?:yet|so far|still)\b)(?:have|hold|maintain) (?:a|any) (?:[\w-]+ ){0,2}?records? that (?:can|could) be (?:located|found|identified|matched)\b'
                  r'[^.!?;]{0,120}?\b(?:using|with|from|based on) (?:the|your) (?:personal )?(?:identifiers|details|information) (?:you )?(?:provided|gave|supplied|sent)\b'),
    # "Your information is not in our system", "there is no data stored in [company] with the email address provided" and
    # "the details you provided do not correspond to any records in our system" read as receipts, so the tool chased a
    # broker that had answered. Each names where they looked or what they looked with, and the sentence ends there: "not in
    # our system yet", "if your information is not in our system, ..." and "do not match any records in our system, so we
    # cannot verify you" say something else.
    ('no_record', r'(?<!\bif )\byour (?:personal )?(?:information|data|details|records?) (?:is|are) not (?:held |stored )?(?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!?;]|$))'
                  r'|\bno (?:personal )?(?:data|information|records?) (?:is |are )?(?:stored|held|kept) (?:in|on|within|by) [^.!?;]{1,60}? (?:with|for|under|matching|associated with) (?:the|your) '
                  r'(?:e-?mail address(?:es)?|identifiers|details|information|name)(?: (?:you )?(?:provided|gave|supplied|sent))?(?= *(?:[.!?;]|$))'
                  r'|\b(?:do|does|did) not (?:correspond|match) (?:to |with )?any (?:of our )?(?:records?|data|entries|profiles?) (?:in|on|within) our (?:systems?|records|databases?|files)(?= *(?:[.!?;]|$))'),
    # Issue 199: "Your request has been honored" says it is done. Read here, after the demands and what says nothing is held,
    # and only where the sentence ends: "honored to the extent we hold data", "honored in part" and "honored, and it will be
    # deleted within 30 days" say less.
    ('done', r'\b(?:(?:this|your|the) (?:(?:privacy|deletion|removal|erasure|data) )?request (?:was|has (?:now )?been) (?:fully |successfully )?honou?red'
             r'|we(?: have|[\'’]ve) (?:now )?(?:fully |successfully )?honou?red (?:this|your|the) (?:(?:privacy|deletion|removal|erasure|data) )?request)'
             r'(?= *(?:[.!?;]|$))'),
    # "Your request has been processed" is done too, but it names no deletion, and a reply that goes on to ask for an ID, a
    # click or more details is not finished: "processed. We require a copy of your ID" closed the request before the demand
    # was read. Read here for the same reason as "honored", so a demand or a reply that nothing is held comes first.
    ('done', r'\b(?:has|have) (?:now |since |already )?been (?:processed|completed)\b|\b(?:we have|we\'ve) (?:now |since |already )?(?:completed|processed)\b|\bsuccessfully processed\b|\brequest (?:is|has been) complete'),
    # Issue 173: "you have reached the incorrect email address ... removal requests should be directed to privacy.compliance@...".
    # Only requests "should be directed to" it: "questions should be directed to support@" closes many receipts and moves nothing.
    # Issue 245: a mailbox kept for legal process answers that removal requests "are not processed through this inbox" and
    # lists the addresses they go to, with no word for sending them there. Only requests not handled by this very mailbox,
    # and only toward a privacy mailbox: "not processed through this inbox. Please use our form. Questions: support@..." is a
    # form redirect, and a receipt with a help desk or legal@ in its footer moves nothing.
    ('moved', r'\b(?:instead|no longer (?:monitored|used|in use|active)|not monitored|new (?:e-?mail )?address|(?:send|direct|forward|submit|resubmit) (?:your|this|the|all|any|such)\b[^.!?]{0,60}\bto'
              r'|(?:reached|contacted|written to|emailed|sent (?:this|your request) to) (?:an? |the )?(?:incorrect|wrong) (?:e-?mail )?(?:address|inbox|mailbox)'
              r'|requests?\b[^.!?]{0,40}?\b(?:should|must) be (?:directed|sent|forwarded|submitted|addressed|emailed) to)\b[^!?]{0,260}?[\w.+-]+@[\w-]+\.\w'
              r'|\brequests(?: for [^.!?]{1,60}?)? are not (?:processed|handled|accepted|actioned) (?:through|via|at|in|from) (?:this|the|our) (?:e-?mail )?(?:inbox|mailbox|address|account)\b'
              r'[^!?]{0,260}?(?<![\w.+-])' + PRIVACY_INBOX + r'[\w-]+\.\w'),
    # Issue 199: "Effective [date], [company] no longer owns, controls, or has access to the prior databases ... unable to process
    # your request". It has nothing left to delete, so it holds nothing on you, and the "unable to process" after it refuses
    # nothing. Only owning, controlling or having access to its databases: "we will no longer own" has not happened, and "no
    # longer holds your data after 30 days" or "no longer uses the records for marketing" may still keep them. After the move
    # above, so a reply that names a new address for the requests still shows it to you.
    ('no_record', r'(?<!\bwill )(?<![\'’]ll )\bno longer ' + OWNS + r'(?:,? (?:or |and )?' + OWNS + r')*,? (?:the|its|our|any|these|those) '
                  r'(?:(?:prior|former|previous|legacy|old|consumer|marketing|mailing) ){0,2}(?:databases?|data ?bases|data ?sets?|data assets|(?:mailing|marketing|consumer|data) lists)\b'),
    # Issue 239: "[Company] has ceased operating as a data broker and no longer possesses personal information collected or
    # maintained in connection with its former data broker activities." It stopped trading data and kept nothing from it, so
    # it holds nothing on you. Stopping is not deleting: "ceased ... Your information will be deleted within 30 days" and
    # "ceased ..., but we still hold records" keep data, "we will cease" has not happened, and "ceased selling" is an opt-out.
    # Here, after the demands and the move, so a click, an ID or a new address beside it still comes first. Both halves in
    # one sentence, each within a short reach, so a long reply is read once.
    ('no_record', r'(?<!\bnot )(?<![\'’]t )\b(?:ceased|stopped|discontinued)\b[^.!?;]{0,60}?\bdata brok(?:er|ers|ing|erage)\b[^.!?;]{0,120}?'
                  r'(?<!\bwill )(?<![\'’]ll )\bno longer (?:possess(?:es)?|holds?|ha(?:s|ve)|maintains?|retains?|keeps?|owns?) (?:any )?'
                  r'(?:personal (?:data|information)|(?:consumer |individual )?(?:data|records|information) (?:about|on|relating to|from|associated with|collected))\b'),
    # "Complete the Data Subject Rights Request Form here" opens a sentence or a step and tells you to; "we will complete the
    # removal from our portal" is a receipt, so words between "complete the" and "form" count only at the start.
    ('use_form', r'\b(?:web ?form|online form|our form|privacy (?:portal|center|request page)|opt[- ]?out (?:form|page|portal)|submit (?:your|the|a) request (?:through|via|using|at|on)|complete (?:the|our) (?:form|portal)|(?:^|(?<=[.!?:;)] ))complete (?:the|our) (?:[\w-]+ ){1,5}?(?:form|portal)|(?:do|does) not (?:accept|process)[^.!?]{0,60}(?:by|via|through|over) e-?mail|(?:sent|submitted|received) (?:by|via|through) e-?mail (?:are|is) not (?:processed|accepted)|not intended for privacy[- ]related requests|not an? (?:approved|accepted|valid|designated) (?:method|channel|way|address) (?:for|of|to) submit(?:ting)?|not monitored)\b|\b(?:this|the|our) (?:e-?mail address|address|inbox|mailbox)\b[^.!?]{0,40}\b(?:does not|cannot|will not) (?:accept|process|take)\b|\b(?:please|you (?:must|need to|will need to|have to))\b[^.!?]{0,80}\b(?:use|complete|submit|fill (?:in|out))\b[^.!?]{0,60}\b(?<!contact )(?:form|portal|privacy (?:choices|cent(?:er|re)))\b|\b(?:to|can|may) (?:opt[- ]?out|submit (?:a|your) request|exercise your (?:privacy )?rights)\b[^.!?]{0,80}\b(?:visit|go to|use|using)\b|\bplease visit\b[^.!?]{0,80}\b(?:opt[- ]?out|privacy|request)'),
    ('use_form', FORM_REDIRECT),
    ('refused', r'\b(?:unable to (?:process|verify|honou?r|complete|fulfil)|cannot (?:process|verify|honou?r|complete|fulfil)|can\'?t (?:process|verify)|(?:is|has been|are) (?:denied|declined|rejected)|we (?:deny|decline)|we (?:reject|refuse) (?:your|the|this|that|such|any|all)(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b|we(?: are|[\'’]re) (?:denying|declining|rejecting|refusing)(?: (?:your|the|this|that|such|any|all))?(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b|not (?:subject to|covered by|applicable)|does not apply|exempt|(?:only|solely) (?:to|for) residents|will not be (?:taking action|acting) on|(?:have|has|had|was|were) (?:now )?(?:been )?(?:closed|cancell?ed)\b[^.!?;]{0,40}?\bwithout (?:taking|having taken) (?:any )?action)\b|\b(?:have|has) not (?:been )?(?:deleted|removed|erased|processed)\b|\bcannot be (?:deleted|removed|erased|processed|completed|honou?red)\b'
                # A refusal said outright read as a receipt or as unclear: "your request has been refused", "we have declined
                # your request", "Example declines your request", "our formal refusal of your deletion request". Only the broker
                # refusing the request: "we have not declined", "a list of processing refusals so your objection is respected",
                # "our refusal to sell" and "your reply declines" (words a reply may quote back) refuse nothing.
                r'|\b(?:requests?|submissions?|applications?)\b[^.!?;]{0,40}?\b(?:is|are|was|were|has been|have been|had been) (?:hereby )?(?:refused|denied|declined|rejected)\b'
                r'|\bwe(?: (?:have|had|must|hereby|therefore|respectfully|regretfully|unfortunately))+ (?:refused?|declined?|rejected|denied) (?:your|the|this|that|such|any|all)'
                r'(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b'
                r'|\b(?!(?:you|reply|response|answer|letter|e-?mail|message)\b)[a-z][\w&.-]* declines (?:to (?:process|act on|honou?r|comply with|fulfil+|action|delete|remove|erase)\b'
                r'|(?:your|the|this|that|such|any|all)(?: [\w\'-]+){0,3}? (?:requests?|submissions?|inquir(?:y|ies)|enquir(?:y|ies)|applications?|demands?)\b)'
                r'|\bour (?:formal |final )?refusal\b(?! to (?:sell|share|rent|trade|disclose))'
                r'|\brefusal of (?:your|the|this) (?:[\w-]+ ){0,2}?(?:requests?|submissions?|applications?)\b'),
    ('suppressed', SUPPRESSION),
    # Issue 199: "we need to verify your identity before processing your request ... filling out the form located at
    # ...". The receipt that follows ("we will respond pursuant to applicable law") used to win. Read after a refusal,
    # so "we were unable to verify your identity through our portal" still refuses, and after a demand, so an ID
    # request beside it still comes first.
    ('use_form', r'\b(?:verify|confirm) your identity\b[^.!?]{0,160}\b(?:form|portal)\b'),
    ('received', r'^(?:just )?confirming that we got your (?:privacy |deletion )?request\b'
                 r'|\byour (?:privacy |deletion )?requests? will be reviewed and processed separately\b'),
    ('received', r'\b(?:received|receipt of|acknowledge|thank you for (?:contacting|your)|ticket|case (?:number|id)|(?:will|\'ll) (?:respond|review|process|get back|delete|remove|erase)|will be (?:deleted|removed|erased|suppressed|processed|completed)|(?:aim|try|strive) to (?:respond|reply|get back)|request has been (?:successfully )?(?:submitted|logged|created))\b'
                 r'|\b(?:not (?:been )?(?:completed|processed|finished) yet|(?:stays?|remains?) open|on file|in progress|pending|under review|being (?:processed|reviewed)|will (?:email|contact|notify|update|reach out to) you|will be in touch)\b'),
    # Checked last, so each reads only a reply nothing above could: a receipt, a demand or a refusal beside it still wins.
    # Issue 136: a list of the request types they processed that names the deletion. A list naming only "do not sell" is
    # set aside for "done" (SALE_ONLY), so it does not reach this.
    ('done', r'\brequest types? (?:that )?(?:we|you) (?:have )?(?:processed|completed|fulfilled)\b[^!?;]{0,200}?\b(?:delete|deletion|erase|erasure)\b'),
    # Issue 137: "we have not found any records" and "we were not able to locate any information" say nothing is held, as
    # "we did not find" does; so does "we did not identify any personal data" (issue 138), read here and not as a taught
    # phrase, which is checked first and would close a reply that refuses or asks for details beside it. What was looked for must follow the verb ("we have not found your request" is about the
    # letter), and a sentence that says the search goes on ("yet", "so far", "the search continues") closes nothing. The
    # look ahead stops after 200 characters, so a long reply with no full stops costs no more than it did.
    ('no_record', r'\b(?:(?:have|has) not (?:found|located|identified|been able to (?:find|locate|identify))|(?:were|was|are|is) not able to (?:find|locate|identify)|(?:did|could) not identify)'
                  r' (?:any |a |your )?(?:personal |matching )?(?:records?|information|data|details|match(?:es)?|profiles?|listings?|entries)\b'
                  r'(?![^.!?;]{0,200}\b(?:yet|so far|still|continu\w*|ongoing|further|more time|remain\w*|at this (?:stage|time|point))\b)'),
]

# Your phone company was asked for the opt-out and to keep your account, so an opt-out answers it in full.
TEL_OPTED_OUT = 'They report a successful opt-out. That is what your phone company was asked for: your account and service stay, so the request is settled.'
MEANING = {
    'suppressed': 'They report a successful opt-out or suppression. They may still hold your data. Deletion is unconfirmed.',
    'done': 'They say it is done. A broker saying so is a claim, not proof, but it is the answer you wanted.',
    'no_record': 'They say they hold nothing on you. Fine. One down.',
    'click_link': 'They want you to click a link to confirm. This tool never clicks links for you. Look at where the link goes: if it is on the broker\'s own website, click it yourself. If it goes anywhere else, ignore it. Decide soon: these links expire, some within the hour, and a request nobody confirms is usually cancelled.',
    'wants_id': 'They want your ID. A company that sells personal data wants more personal data. No.',
    'use_form': 'They want you to use their web form. You already asked in writing; they just prefer a form with a CAPTCHA.',
    'wants_details': 'They want more details about you before they will delete the details they have about you.',
    'refused': 'They refused. Answer once; if they refuse again, send the final notice.',
    'received': 'An automatic "we got it". Means nothing yet. The clock keeps running.',
    'bounced': 'Your letter bounced: that address is dead and nothing reached them. Look on their own website for a privacy address or a form.',
    'moved': 'They want the request sent to a different address. I only believe an address on the broker\'s own domain; check any other one on their website before you use it.',
    'unclear': 'I cannot tell what this means. Read it yourself; if they ask for a link click or an ID, do not.',
}


# Words that mention something without saying it happened or is wanted. Each runs to the next comma or the end of the
# sentence, and is removed before the rules named for it are checked.
# "You do not need to fill in the opt-out form" is not a demand to use the form (checked for every rule).
NOT_NEEDED = r'\b(?:(?:do|does|did) not|don\'?t|doesn\'?t|no) need to\b[^.!?;]*'
# "We have not asked for any additional information" and "we do not require government identification" deny a demand;
# read as the demand, they got an answer about an ID or details nobody asked for. Set aside to the next comma or "but",
# so "we do not require ID, but please send your date of birth" is still a demand for details.
NOT_ASKED = (r'\b(?:(?:do|does|did|have|has|had) not|don[\'’]?t|doesn[\'’]?t|didn[\'’]?t|haven[\'’]?t|hasn[\'’]?t|never)'
             r' (?:ask(?:ed)?|request(?:ed)?|require[ds]?|need(?:ed)?|demand(?:ed)?)\b(?:(?!\bbut\b| - |[–—])[^.!?;,:])*'
             # "Your message states that we required an identity document" quotes our letter back to deny it
             r'|\b(?:states?|claims?|says|said|suggests?) that (?:we|[\w.\'’ -]{1,40}) (?:required|asked|demanded|requested)\b(?:(?! - |[–—])[^.!?;,:])*')
# "You are not required to provide additional information", "no further information is required from you" and "we are not
# asking you to provide any" deny it too. "... other than a copy of your passport" and "... unless" end the denial.
NOT_ASKED += (r'|\b(?:(?:is|are|am) not (?:asking (?:you )?(?:for|to)|(?:requesting|requiring|seeking) (?:any |from you )?)|you are not (?:required|obliged|obligated) to (?:provide|send|submit|give|supply)'
              r'|(?:(?:need|require) )?no (?:additional|further|more|other) (?:information|details|identification|verification|documents?)(?: (?:or|and) [\w-]+)? (?:(?:is|are) (?:required|needed|necessary|requested)|from you)'
              r'|providing (?:additional|further|more) (?:information|details) is not (?:required|needed|necessary))\b'
              r'(?:(?!\b(?:but|other than|except|apart from|besides|beyond|unless|until)\b| - |[–—])[^.!?;,:])*')
# A colon or a dash ends the denial as a comma does: "we do not require a notarized letter - please send a copy of your ID"
# still asks for the ID.
# "We will write once all actions have been completed" is not done; "after review, it has been deleted" still is.
NOT_YET = r'\b(?:once|when|after|until|as soon as|if)\b[^,.!?;]*'
# "We will be in touch if we need any additional information" is not a request for more details,
# and nor is "if you require further details ... please visit our privacy policy": that offers details and points to a page.
# "If you have any additional information to add, feel free to reply" invites more; it does not demand it.
# "If additional information is needed, we will contact you" says it in the passive (issue 97).
# Look ahead to the policy link. Only set aside the offer itself, so a request for details before the link still counts.
IF_WE_NEED = r'\bif (?:[^,.!?;]{0,60}?\bor )?(?:we|they|our team) (?:reasonably )?(?:need|require)s?\b[^,.!?;]*|\bif (?:any )?(?:additional|more|further|other) (?:information|details|identifiers) (?:is|are) (?:needed|required|necessary)\b[^,.!?;]*|\bif you have (?:any )?(?:additional|more|further|other) (?:information|details|context)\b[^.!?;]{0,300}?\b(?:feel free|you (?:may|can)|(?:are|be) welcome)\b[^.!?;]*|\b(?:if you (?:need|require|want|would like|wish to (?:have|receive|obtain|know))|for) (?:any )?(?:additional|more|further) (?:information|details)\b(?=[^.!?;]{0,500}?\b(?:see|visit|refer|consult|click|go to|please (?:review|view|read))\b)'
# ("Please review our policy" points to a page; "please provide your address so we can review your request" does not.)
# ... and the same pointer the other way round: "please see our privacy policy for more information". Only where it ends
# the sentence: "please see the attached form for further details and reply with your date of birth" still asks.
IF_WE_NEED += (r'|\b(?:see|visit|refer to|consult|review|view|read) (?:our|the)\b[^.!?;]{0,80}?\bfor (?:any )?(?:additional|more|further) '
               r'(?:information|details)\b(?: (?:about|on|regarding|concerning)\b[^,.!?;:]*)?(?= *(?:[.!?;]|$))')
# "We have processed your request and were unable to find any data" is not a deletion: nothing was held.
NOTHING_FOUND = r'\b(?:processed|completed?)\b(?:(?!delet|remov|eras|suppress)[^!?]){0,80}?\b(?:(?:unable to|did not|could not|cannot) (?:find|locate)|found no)\b'
# "It has not been processed yet" and "we need an additional 45 days" are not refusals: a sentence that says the
# request is still open is set aside, and so is "if we are unable to verify it, we will write".
# Issue 199: in "the state does not, yet, have privacy regulations" the "yet" is about a law, not the request, so a
# "yet" with a law close behind it does not count; "not deleted, yet, because it is in the queue" still says it is open.
STILL_OPEN_WORDS = r'\b(?:yet(?![^.!?;]{0,40}\b(?:laws?|regulations?|legislation|statutes?)\b)|pending|in progress|under review|being (?:processed|reviewed)|additional (?:time|\d+ (?:calendar |business )?days))\b'
STILL_OPEN = r'[^.!?;]*' + STILL_OPEN_WORDS + r'[^.!?;]*'
# "Your request has been processed and your record will be removed within 30 days" is a promise, not a deletion:
# nothing is gone yet, so the request stays open and is chased like any other.
PROMISED = r'\b(?:processed|completed?|actioned)\b(?:(?!delet|remov|eras|suppress)[^!?]){0,120}?\b(?:if (?:present|found|it exists)|will be (?:deleted|removed|erased|suppressed)|(?:will|[\'’]ll|shall) (?:delete|remove|erase|suppress)|within \d+ (?:business |calendar |working )?days)\b'
# "Your request has been processed to the extent we hold data about you" and "... completed, if we have any records" say
# only what would have happened. Set aside from the claim to the condition, in the same sentence; "processed to the extent
# required by law" holds nothing back and stays done.
ONLY_IF_HELD = (r'\b(?:processed|completed?)\b[^.!?;]{0,80}?\b(?:if|to the extent(?: that)?) (?:any|there (?:is|are|was|were)|(?:we|they|it|our [\w-]+) '
                r'(?:holds?|held|have|has|had|maintain\w*|stores?|stored|possess\w*|keeps?|kept|retain\w*))\b')
# Issue 111: a deletion they cannot vouch for, that only may have happened, or that depends on whether they held anything
# says nothing happened. "We cannot confirm that your data has been deleted", "it may have been removed" and "if we hold
# any records, they have been deleted" are set aside to the end of their sentence; "we can confirm it has been deleted" stays.
NOT_SAID = (r'\b(?:cannot|can ?not|can[\'’]?t|could ?n[o\'’]?t|unable to|not able to)\b (?:confirm|verify|guarantee|say|tell|state|determine)\b[^.!?;]*'
            r'|\b(?:may|might|could|should) (?:already |now )?have been\b[^.!?;]*'
            r'|\bif (?:any|there (?:is|are|was|were)|you (?:were|are|appear\w*) (?:in|on|listed)|(?:we|they|it|our (?:company|systems?|records|databases?)) (?:holds?|held|have|has|had|maintain\w*|stores?|stored|possess\w*|keeps?|kept|retain\w*|finds?|found|locate[sd]?))\b[^.!?;]*'
            # An auto-responder that "does not constitute confirmation that your request has been processed" says it has
            # not been (issue 138).
            r'|\b(?:does|do|did|is|are) not (?:constitute|represent|amount to|serve as|mean|indicate|imply|confirm)\b[^.!?;]*'
            r'|\b(?:is|are) not (?:a|an|your) (?:confirmation|notice|notification)\b[^.!?;]*')
# Issue 136: the letter asks for deletion and for an end to the sale of your data. "Your Do Not Sell request has been
# processed" confirms only the second, so a sentence that names a sale opt-out and no deletion is set aside for "done".
# A list of processed request types is one sentence: "1." numbers an item and ends nothing.
SALE_ONLY = r'\b(?:do[- ]not[- ](?:sell|share)|opt(?:ed)?[- ]?out of (?:the )?(?:sale|sharing))\b'
DELETION_WORDS = r'\b(?:delet|eras|remov)'
LIST_SENTENCE = r'(?<!\d)[.!?;]'
# "No data was deleted", "it has not been removed": said anywhere in the reply, the deletion did not happen, whatever else it
# says was "processed". Checked over the whole reply, unlike what is set aside, which takes words out of one sentence.
DENIED = (r'\b(?:have|has|had|was|were|is|are) not (?:yet )?(?:been )?(?:deleted|removed|erased|suppressed)\b'
          r'|\b(?:no|none of (?:your|the|our)) (?:personal )?(?:data|information|records?|details)\b[^.!?;]{0,30}?\b(?:was|were|has been|have been|is being|will be) (?:deleted|removed|erased|suppressed)\b'
          r'|\bnothing (?:was|has been|will be) (?:deleted|removed|erased|suppressed)\b')
# "We cannot confirm whether we hold information under another email": a search they say may have missed you closes nothing.
HEDGED = r'\b(?:cannot|can ?not|can[\'’]?t|could ?n[o\'’]?t|unable to|not able to)\b (?:confirm|say|tell|determine|rule out|guarantee)\b (?:whether|if)\b'
# An empty result from one system is provisional if a search continues anywhere in the reply.
SEARCH_CONTINUES = (r'\b(?:we(?: are|[\'’]re)|our team is) (?:still )?(?:checking|searching|investigating|reviewing)\b'
                    # An offer such as "send us more details and we will check further" is conditional.
                    r'|(?:^|(?<=[.!?;] ))we(?: will|[\'’]ll| continue to) (?:also |then |continue to )?(?:check|search|investigate|review)\b'
                    # "If you believe this decision is in error, you may appeal ... We will review your concerns and respond in
                    # writing" offers to hear an appeal (issue 199); it is not a search that goes on.
                    r'(?! (?:your|the|any|this|that) (?:concerns?|appeals?|objections?|complaints?|disputes?)\b)'
                    r'|\b(?:search|investigation|review) (?:continues|is (?:still )?(?:ongoing|in progress|underway))\b'
                    r'|\b(?:request|case) (?:remains|is still) open\b')
# "If you received an SMS on an Italian number, reply with that number. We will check which campaign it belongs to": a check
# that waits for something you may send is an offer, not a search going on. It counts as an offer only when the sentence
# just before asks you to send something to check (a number, an ID, details) and the check opens the next sentence. "If you
# have questions, reply to this email. We will review the remaining systems" asks for nothing to check, so that search is
# still going on, and so is "the details cannot be found. We will check our archives".
# The thing to send must be what is sent: "send us your phone number", "reply to this email with that number". "Reply using
# the link below" and "reply for more information" ask for nothing to check.
# Keep the condition itself when setting the offer aside: it can say the case is still open. A direct demand,
# or a check of other records that does not refer back to what the person might send, still counts.
OFFER_TO_CHECK = (r'((?:^|(?<=[.!?;] ))if you\b[^.!?;]{0,200}?\b(?:send|reply|respond|share|provide|forward|give)'
                  r'(?: (?:us|it|them|back)){0,2}(?: to (?:this|our|the) (?:e-?mail|address|message|team|mailbox))?(?: with)? '
                  r'(?:your|the|that|this|those|these|its|their|any|a|an)(?: [\w\'’-]+){0,3}? '
                  r'(?:(?:phone |mobile |telephone )?numbers?|identifiers?|ids?|handles?|details|information|screenshots?|urls?|links?|copy|(?:e-?mail|postal|street|home|mailing) address(?:es)?)\b'
                  r'[^.!?;]{0,200}[.!?;] *)we(?: will|[\'’]ll) (?:also |then )?(?:check|search|investigate|review) '
                  r'(?:(?:it|this|that|them|these|those)(?= *[.!?;]|$)|which campaign it belongs to\b'
                  r'|our systems(?: and process your request for any matching records)?(?= *[.!;]|$))')
# "We have no record of receiving your request" is about the letter, not the person; "if no records are found, there is
# nothing to delete" says what would happen. Neither says they hold nothing on you.
NO_RECORD_OF_US = r'\bno (?:records?|trace) of (?:(?:your|the|a|an|any|this|our) )?(?:receiv|request|e-?mail|letter|message|correspondence|previous|prior|earlier)\w*\b[^.!?;]*|\bif\b[^,.!?;]*'
# "We did not find your request in our records" is about the letter too (issue 137). "Your email" is the letter
# only when it is looked for in an inbox; "we could not find your email address" is about the person.
NO_RECORD_OF_US += (r'|\b(?:did|do|have|has|could) not (?:find|found|locate|located) (?:your|the|this|that|our|a|an|any) '
                    r'(?:request|e-?mail(?=s? (?:in|to|into) (?:our|the|this|that) (?:inbox|mailbox))|letter|message|correspondence|ticket|submission)\w*\b[^.!?;,]*')
NO_RECORD_OF_US += r'|\bunable to (?:find|locate) (?:your|the|this|that|our|a|an|any) (?:request|e-?mail(?! address)|letter|message|correspondence|ticket|submission)\b[^.!?;,]*'
# "Your data has been deleted. For any future request, please use our online form" says how to ask next time; the
# deletion is the answer (PR 105).
NEXT_TIME = r'\b(?:for|in|with) (?:any |all )?(?:future|further|other|new|subsequent|additional) (?:requests?|enquir\w*|inquir\w*|questions?|privacy matters)\b[^.!?;]*'
# "We will send you an email confirming that your record has been opted out" tells what a later email will say (issue 97).
# Set aside from the promise to the end of its sentence; "we can confirm it has been deleted" and "it has been deleted,
# and you will receive a confirmation" still say it happened.
WILL_TELL = r'\b(?:will|[\'’]ll|shall) (?:send|e-?mail|notify|write|confirm|let you know|receive)\b[^.!?;]*'
# An out-of-office note says "unable to respond" or "cannot process email" about the sender's week, not about the request.
AUTOMATIC = r'(?:(?:re|fwd?|aw|tr) ?: ?)*(?:auto(?:matic)?[- ]?(?:reply|response)|out of (?:the )?office) ?:'
# Separate thanks and optional offers from a new request for a postal identifier.
IF_WE_NEED += (r'|\bthank(?:s| you) for (?:[\w-]+ ){0,4}?(?:additional|more|further) (?:information|details)\b'
               r'|\bif you (?:would like us to investigate (?:this matter )?further|believe (?:that )?we hold other information),? please (?:could|can) you provide (?:some )?(?:additional|further) information\b'
               r'|\bif you have not already done so, please provide [^.!?;]{1,90} as this may help us\b')
# "Further information on your rights is available at ..." opens a sentence and points to a page, and "our previous request
# for additional information was intended to help" explains an old demand. Neither asks for anything now.
IF_WE_NEED += (r'|(?:^|(?<=[.!?;:] ))(?:additional|more|further) (?:information|details) (?:on|about|regarding|concerning)\b[^.!?;]{0,200}?\b(?:(?:is|are) available|(?:can|may) be (?:found|obtained))\b'
               r'|\bour (?:previous|earlier|prior|initial) request for (?:additional|more|further) (?:information|details) was (?:only )?(?:intended|meant)\b')
NEXT_TIME += r'|\bif you have (?:more than one|another|additional) e-?mail address\b[^.!?;]{0,200}?\b(?:web ?form|online form)\b'
# "For more information, contact us" and "visit our site for more information about your rights" point somewhere; only
# after a word that asks ("we must ask you for more information", "our request for more details") is it a demand. And
# "if you have any questions or require additional information, contact us" offers it to you.
ASKED_FOR = ''.join(r'(?<!\b' + word + ' )' for word in ('ask', 'asks', 'asked', 'asking', 'ask you', 'asks you', 'asked you', 'asking you',
                                                          'request', 'requests', 'requested', 'requesting', 'wait', 'waiting', 'need'))
IF_WE_NEED += (r'|(?:^|(?<=[.!?;:] ))for (?:any |some )?' + MORE + r'\b'
               r'|\b(?=for )' + ASKED_FOR + r'for (?:any |some )?' + MORE + r'\b(?:(?= *(?:[.!?;,]|$))| (?:about|on|regarding|concerning|as to)\b[^,.!?;:]*)'
               # The wish must be yours and for the information itself: "if you want us to delete it we need additional
               # information" still asks.
               r'|\b(?:if|should) you (?:have (?:any )?(?:further |additional |other |more )?(?:questions|concerns|queries|comments),? (?:or|and) )?'
               r'(?:need|require|want|would like|wish(?: to (?:have|receive|obtain|know))?) (?:any |some )?' + MORE + r'\b')
# A demand that waits on a condition of yours asks for nothing now (ASKS_FOR_MORE reads the demand alone). "Should you
# nevertheless have reason to believe that we hold personal data relating to you, we would ask you to provide further
# details" follows "we do not hold any personal data relating to you"; "if you believe this determination was made in
# error, please respond with detailed information" invites an appeal; "if you have made a request to disclose
# information, we require additional information" is about a request you did not make; "in some cases, we may require
# additional information" says it might happen. Each is set aside to the end of its sentence; the first only where what it
# asks for is more information in general: "if you believe we hold other information, please provide your postal address"
# names the one detail they search on, and that is a demand. "If you want us to delete
# it, we need additional information" still asks: wanting the deletion is the request itself.
# To the end of the sentence, or to a new clause that may ask on its own: "..., and we need your phone number".
NEW_CLAUSE = r',? (?:and|but|however) (?:we|you|please|our|kindly)\b'
TO_THE_END = r'(?:(?!' + NEW_CLAUSE + r')[^.!?;])*'
# The look ahead goes to the first giving word and then to what is asked: what follows a later giving word follows the
# first one too, so it finds the same replies. Each part stops within a few hundred letters, so a sentence is read once
# for each "if you believe" in it, not once for every giving word as well: "if you believe send" said a thousand times
# with no full stop took two minutes.
TO_GIVE = r'(?:(?!' + NEW_CLAUSE + r'|\b' + GIVE + r'\b)[^.!?;]){0,300}\b' + GIVE + r'\b'
IF_WE_NEED += (r'|\b(?:if|should) you (?:nevertheless |still |do )?(?:have (?:any |good )?reason to (?:believe|think|suspect)|believe|think|suspect|feel)\b'
               + r'(?=' + TO_GIVE + r'(?:(?!' + NEW_CLAUSE + r')[^.!?;]){0,300}?\b(?:further|additional|more|other|detailed|supporting) (?:details|information|evidence)\b)' + TO_THE_END
               + r'|\bif you (?:have |had )?(?:made|submitted|sent|are making) (?:a |an )?requests? (?:to (?:disclose|know|access|receive|obtain)|for (?:access|disclosure|a copy))\b' + TO_THE_END
               + r'|\b(?:in (?:some|certain|rare|limited) (?:cases|circumstances|instances)|where (?:necessary|needed|appropriate|required)|if (?:necessary|needed)|when (?:necessary|needed)|occasionally|sometimes),? '
               r'(?:[\w-]+ ){0,2}?(?:may|might|could) (?:also )?(?:need|require|request|ask(?: you)? for)\b' + TO_THE_END)
SET_ASIDE = {'done': NOT_SAID + '|' + NOT_YET + '|' + NOTHING_FOUND + '|' + PROMISED + '|' + ONLY_IF_HELD + '|' + WILL_TELL, 'wants_details': IF_WE_NEED, 'refused': NOT_YET + '|' + STILL_OPEN,
             'no_record': NO_RECORD_OF_US, 'use_form': NEXT_TIME}
SET_ASIDE['suppressed'] = SET_ASIDE['done'] + r'|\bwhether\b[^.!?;]*'
# What rules a reading out wherever it is said in the reply. Both close a request, and a wrong close costs far more than a
# reply left for you to read, so either one gives way to a denial or a hedge anywhere in it.
NOT_IF = {'done': DENIED + '|' + HEDGED, 'no_record': HEDGED + '|' + SEARCH_CONTINUES,
          'suppressed': DENIED + '|' + HEDGED + r'|' + STILL_OPEN_WORDS
                        + r'|\b(?:unsuccessful|failed|not (?:yet )?(?:been )?(?:blocked|opted out|successful))\b'
                        + r'|' + SUPPRESSION + r'(?: of [^.!?;]{0,120}?)? *(?:\?|(?:only )?(?:if|once|when|after|unless)\b)'}
# "Please reply within 15 days. If you do not, we will be unable to complete the request" warns of a refusal that has not
# happened. NOT_YET stops at the comma, so the warning after it is set aside too, to the end of its sentence.
# Only a missing answer from you or to them: "if you do not reside in California, we cannot" is a refusal and stays.
# "Without your reply" warns only where it opens the sentence: "it was closed without a response and cannot be completed"
# says it has already happened, and that is a refusal.
IF_NO_ANSWER = (r'\bif (?:you|we) (?:do not|don\'?t|does not|doesn\'?t|did not|didn\'?t)(?:,| (?:reply|respond|verify|confirm|answer|complete|provide|hear|receive)\w*\b)'
                r'|\bif we (?:receive|hear) no\b|(?:^|(?<=[.!?;:])) *without (?:a|your) (?:reply|response)\b')
IF_NO_ANSWER = '(?:' + IF_NO_ANSWER + r')[^.!?;]{0,200}'
# "No part of the request is declined", "nothing in this request was refused" and "none of your requests were rejected"
# deny a refusal; "state the specific reason any part of the request is declined" asks about one (words a reply may quote
# back). Each is taken out to the end of its sentence before a refusal is looked for. The denial stops at a comma or a new
# clause: "none of it was kept, and your request has been declined" still refuses.
REFUSED_WORD = r'(?:is|are|was|were|has been|have been|had been|will be) (?:refused|denied|declined|rejected)\b'
NONE_REFUSED = (r'\b(?:no (?:part|portion|aspect|element)|nothing|none|not (?:one|any part))\b'
                r'(?:(?!\b(?:and|but|however|so|because|although)\b)[^.!?;,]){0,80}?\b' + REFUSED_WORD
                + r'|\b(?:state|explain|give|tell|provide|set out|specify|let (?:me|us) know)(?: (?:me|us))? (?:the |a |any )?(?:specific |exact )?reasons? (?:why |that )?'
                r'(?:it|this|that|any part of [^.!?;,]{0,60}?|(?:the|your|this|my) (?:[\w-]+ ){0,2}?requests?) ' + REFUSED_WORD)
NONE_REFUSED = '(?:' + NONE_REFUSED + r')[^.!?;]{0,200}'


def set_aside(kind, flat):
    """The reply without the words set aside for a rule. For "refused" it gives exactly what
    re.sub(SET_ASIDE['refused'], ' ', flat) gives, in time that grows with the length of the reply and not with its
    square: that pattern looks ahead to the end of the sentence from every letter, so a long reply with no full stops
    (a table, a footer, a pasted log) held up everything behind it. Here each sentence is asked once where its last
    still-open word is; before that word the pattern always matches where it stands, and after it only a "once ..."
    clause can. A warning about a missing answer (IF_NO_ANSWER) and a refusal denied or asked about (NONE_REFUSED) are
    taken out first; each starts at a fixed phrase and stops within its sentence, so they add no square time."""
    if kind == 'done':  # a sale opt-out alone leaves the deletion open (issue 136)
        flat = ''.join(piece for piece in re.split('(' + LIST_SENTENCE + ')', flat)
                       if not (re.search(SALE_ONLY, piece) and not re.search(DELETION_WORDS, piece)))
        if re.search(SUPPRESSION, flat) and not re.search(r'\b(?:deleted|removed|erased)\b', flat):
            return ''  # "request completed" alongside a suppression is still only a suppression
    if kind != 'refused':
        return re.sub(SET_ASIDE[kind], ' ', flat)
    flat = re.sub(NONE_REFUSED, ' ', re.sub(IF_NO_ANSWER, ' ', flat))
    either, not_yet, out = re.compile(SET_ASIDE['refused']), re.compile(NOT_YET), []
    for piece in re.split(r'([.!?;])', flat):
        last, at = max((found.start() for found in re.finditer(STILL_OPEN_WORDS, piece)), default=-1), 0
        while True:
            found = (either if at <= last else not_yet).search(piece, at)
            if not found:
                break
            out += [piece[at:found.start()], ' ']
            at = found.end()
        out.append(piece[at:])
    return ''.join(out)


# The tool rewrites its own rules. A reply it cannot read costs you one line: a few words from it and what they meant.
# From then on it reads that reply by itself. learned.json holds the rules people sent in, so everyone's copy gets smarter.
# Replies that still want something from the person, or say the letter did not arrive: a taught rule never closes one.
HOLDS_OPEN = ('bounced', 'click_link', 'wants_id', 'wants_details', 'moved', 'use_form', 'refused')
# Words found in nearly every reply, receipts and refusals alike. A rule that closes a request needs at least one other word.
EVERYDAY_WORDS = set('''a an the and or but of to in on at for from by with as is are was were be been being has have had do does did will would can could
    shall should may might must this that these those it its we us our ours you your yours i me my they them their he she his her
    not no yes please thank thanks kindly regards dear hello hi team support privacy customer service department
    request requests requested email e-mail mail message letter inquiry enquiry ticket case reference response reply
    data information personal details record records account file your's received receive receipt contact contacted contacting
    about regarding concerning further additional any all some more other time now today soon here there so if when which
    who what process processed processing review reviewed handle handled'''.split())
LEARNED = json.loads((storage.DATA / 'learned.json').read_text(encoding='utf-8')) if (storage.DATA / 'learned.json').exists() else []


def teach(state, kind, phrase):
    phrase = ' '.join(str(phrase).lower().split())
    if kind not in MEANING or kind == 'unclear':
        raise errors.Oops('What it meant must be one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.')
    if not 2 <= len(phrase.split()) <= 12:
        raise errors.Oops('Give 2 to 12 words from the reply; that was ' + str(len(phrase.split())) + '. A short piece that carries the meaning is enough.')
    if re.search(r'[\d@/]', phrase):
        raise errors.Oops('Leave out numbers, addresses and links: a rule is meant to be shared, so it carries nothing about anyone.')
    if (kind in SETTLED or kind == 'suppressed') and set(re.findall(r"[\w'’]+", phrase)) <= EVERYDAY_WORDS:
        # "your request" taught as done would close every request whose next reply says "we received your request".
        raise errors.Oops('"' + phrase + '" is in almost every reply, so as a rule that closes a request it would close requests that are still open. '
                          'Give the words that say it is ' + {'done': 'deleted', 'suppressed': 'suppressed', 'no_record': 'not held'}[kind] + '.')
    state['learned'] = [rule for rule in state.get('learned', []) if rule[1] != phrase] + [[kind, phrase]]
    return {'rules_you_taught': len(state['learned']), 'share': share(state)}


def share(state):  # what you taught it, with nothing about you in it; post it as an issue and every copy learns it
    return [kind + ': ' + phrase for kind, phrase in state.get('learned', [])]


# What is read of one reply from a mailbox or a paste. A broker's answer is a page or two; a rule that looks ahead through
# a sentence costs more the longer the reply, so one made very long on purpose could hold a run, and every run behind it.
READ_LIMIT = 100000


def short_answer(text, letter, company):
    """Two brief replies from issue 199. A question, condition or promise alongside them leaves the request open."""
    if not (letter or company):
        return
    # The inbox includes the subject. After without_our_words takes out our subject, its closing bracket remains.
    statement = re.sub(r'^(?:re: )?(?:(?:\[?req-[0-9a-f]{8}\]?|\]) )?(?:thank you for contacting us[.!] )?', '', text)
    if statement.endswith(('.', '!')):
        statement = statement[:-1]
    # "No one has processed ..." and a different company's reply cannot settle this request.
    sender, processed, rest = statement.partition(' has processed your data deletion request')
    if processed and not rest and company:
        name = inbound.core_name(company)
        if sender == company.lower().replace('’', "'") or (len(name) >= 5 and sender == name):
            return 'done'
    # Read the exact name we sent, even if the profile has changed since. A ticket, an account or somebody
    # else missing from their database says nothing about you. No name goes into a taught or shared rule.
    if letter and statement.startswith('we do not have '):
        listed = re.search(r'(?m)^  Full legal name: (.+)$', letter)
        if listed:
            full_name = listed[1].lower().replace('’', "'")
            if statement in (f'we do not have {article} {full_name} in our database' for article in ('a', 'an')):
                return 'no_record'


def classify(text, learned=(), automatic=False, *, letter='', company=''):
    flat = re.sub(NOT_ASKED, ' ', re.sub(NOT_NEEDED, ' ', ' '.join(str(text).lower().split())))
    said = {}

    def words_for(kind):  # the reply as a rule for this meaning reads it, or None where something in it rules the meaning out
        if kind not in said:
            checked = re.sub(OFFER_TO_CHECK, r'\1', flat) if kind == 'no_record' and 'if you' in flat else flat
            said[kind] = None if kind in NOT_IF and re.search(NOT_IF[kind], checked) else set_aside(kind, flat) if kind in SET_ASIDE else flat
        return said[kind]
    def built_in():
        fallback = 'unclear'
        for kind, pattern in REPLY_RULES:
            if words_for(kind) is not None and re.search(pattern, words_for(kind)):
                if kind == 'received':
                    fallback = kind
                    break
                # An automatic reply refuses nothing: an out-of-office note by its subject, or a mail an autoresponder
                # sent by its headers. What the mail says still counts (a demand, a move, a deletion, a receipt).
                return 'received' if kind == 'refused' and (re.match(AUTOMATIC, flat) or automatic) else kind
        outcome = short_answer(flat, letter, company)
        return outcome if outcome and words_for(outcome) == flat else fallback
    # A rule someone taught is checked first, against the same words as the built-in rule for its meaning: a taught
    # "has been deleted" must not bring back what the safeguards above took out (issue 111). A taught rule that closes
    # the request gives way when the built-in rules find a demand, a refusal or a bounce in the same reply: one taught
    # phrase applies to every broker, and a reply that asks for an ID must never close a request because it also
    # carries the taught words.
    # The first taught rule that matches decides. A person's own rules come before the shared ones, newest first: teach()
    # moves a re-taught phrase to the end, so a later correction is read before an older, broader rule (issue 199, PR
    # #248). The shared list keeps learned.json's order. In each list a taught receipt is tried last: "replies to this
    # automated message are not reviewed" must not hide "please use our online privacy request form" in the same reply,
    # whichever was added first (sorted() keeps every other rule where it was).
    def receipts_last(rules):
        return sorted(rules, key=lambda rule: rule[0] == 'received')
    for kind, phrase in [*receipts_last(reversed(learned)), *receipts_last(LEARNED)]:
        if kind in MEANING and phrase in (words_for(kind) or ''):
            if (kind in SETTLED or kind == 'suppressed') and built_in() in HOLDS_OPEN:
                return built_in()
            # A taught receipt gives way to a new address or a bounce (issue 173): "does not constitute confirmation" closed
            # AmeriList's "you have reached the incorrect email address", so the letter never went to the address it named.
            # Only these two: a receipt taught over a misread refusal or "use our form" must keep fixing that misread.
            if kind == 'received' and built_in() in ('moved', 'bounced'):
                return built_in()
            return kind
    return built_in()


# The broker's own number for the request (issue 115): "Ticket #48213", "Case Number: 00123456", "your request ID is
# DSR-10447", "Your request (12345) has been received", "[#REQ-237981]". Quoting it in a follow-up or a complaint shows the request entered their system. A
# number has a digit and at least four characters; ours (req-...) and dates are not theirs. Not "confirmation" or
# "code": those are what a broker sends to verify you, not a number for the request.
# Each run of spaces is taken by one \s* only: "\s*[:#]?\s*\(?#?\s*" let three of them share one run, so "ticket"
# followed by a few thousand spaces took minutes, and a reply made that way held up every run behind it. The text it
# finds is the same: spaces, then a ":" or "#" with spaces after it, then "(" or "#" with spaces after them.
THEIR_LABEL = r'\b(?:ticket|case|request|reference|ref|incident|inquiry|enquiry|submission|dsar|dsr)(?:\s*(?:number|no\.?|num|id))?(?:\s+is)?\s*(?:[:#]\s*)?(?:\(#?\s*|#\s*)?([A-Za-z0-9][\w-]{3,40})'
THEIR_STAMP = r'#([A-Za-z]{2,8}-\d{3,})\b|\b((?:DSAR|DSR|REQ|CASE|TKT|INC)-\d{4,})\b'


def their_ref(text, ours=''):
    """The first number a broker's reply gives its request, in its own spelling; '' if none. `ours` is the reply as the
    rules read it, with every sentence of our own letters taken out: a number only in what we wrote is not theirs."""
    for match in re.finditer(THEIR_LABEL + '|' + THEIR_STAMP, str(text), re.I):
        number = next(part for part in match.groups() if part).rstrip('-_')
        if (re.search(r'\d', number) and len(number) >= 4 and not re.fullmatch(r'req-[0-9a-f]{8}', number, re.I)
                and not re.fullmatch(r'\d{1,4}[-_]\d{1,2}[-_]\d{1,4}', number) and (not ours or number.lower() in ours)):
            return number
    return ''


def find_ref(state, text):
    """Replies quote the subject line, and the subject line carries the reference."""
    for ref in re.findall(r'req-[0-9a-f]{8}', str(text).lower()):
        if ref in state['requests']:
            return ref
    return ''


def maybe_refs(state, text, most=9):
    """Requests a reply with no reference could answer (issue 115). Brokers rewrite subject lines, and the reference goes
    with them; what stays is the broker: its mail domain on a pasted From line or in a signature, or its name in the letter
    it quotes. A mail provider's domain says nothing, and a name counts only as whole words, without its legal form.
    Nothing is recorded from this: the person picks. A name is the weaker sign, since footers and dates carry names too
    ("Follow us on LinkedIn", "Wednesday"), and some brokers are called that."""
    flat = ' '.join(str(text).lower().split())
    def sign(broker):
        """2 when the reply carries the broker's own mail domain, 1 when only its name, 0 when neither."""
        domain = addresses.email_domain(broker.get('email'))
        if domain and domain not in inbound.SHARED_MAIL and re.search(r'(?<![\w-])' + re.escape(domain) + r'(?![\w-])', flat):
            return 2
        words = registry.name_key(broker.get('name', '')).split()
        return int(len(''.join(words)) >= 4 and bool(re.search(r'(?<!\w)' + r'\W+'.join(map(re.escape, words)) + r'(?!\w)', flat)))
    found = [(sign(state['brokers'].get(request['broker']) or {}), request) for request in state['requests'].values()]
    found = [(how, request) for how, request in found if how]
    # The person types the first number in a hurry, so the likeliest comes first: the company's own mail domain, then a
    # name alone; a request still open, then a closed one (a broker can confirm a deletion after an earlier receipt);
    # the latest letter, then older ones, then letters never marked sent (issue 96). A name alone still counts when a
    # domain matched too: a broker can answer from a privacy service's domain, not the one the letter went to.
    found.sort(key=lambda pair: (-pair[0], pair[1]['state'] in inbound.CLOSED, -(pair[1].get('sent_at') or 0)))
    return [request['ref'] for _, request in found[:most]]


def about(state, ref):
    """One line that tells requests apart: the reference, the company, when the letter went, where it stands."""
    request = state['requests'][ref]
    company = (state['brokers'].get(request['broker']) or {}).get('name', request['broker'])
    went = 'sent ' + clock.day(request['sent_at']) if request.get('sent_at') else ''
    theirs = 'their number ' + request['their_ref'] if request.get('their_ref') else ''
    return '  '.join(part for part in (ref, company, went, tracker.request_states(state)[ref], theirs) if part)


# Replies quote the letter they answer, and our letters name the very outcomes the rules look for: "the specific reason
# any part of this request is declined", "if you hold no record matching the details", "you have asked for an identity
# document". Read as the broker's words, a quoted reminder closes a request that is still open and a quoted answer counts
# as a second refusal. So every sentence the tool writes on a request is taken out of the reply before it is read.
def our_letters(state, request):
    """Everything this tool writes on a request, in its current words, the way a broker would quote it back."""
    profile, broker, law, ref = person.for_broker(state['profile'], state['brokers'][request['broker']]), state['brokers'][request['broker']], request['law'], request['ref']
    letters = [request['subject'], request['body'], templates.form_text(profile, law, ref), templates.ID_WALL]
    letters += [templates.first_letter(profile, broker, law, ref, everything)[1] for everything in (None, True, False)]
    if request.get('sent_at'):
        letters += [templates.reminder_letter(profile, broker, law, request)[1]] + [templates.answer_letter(profile, broker, law, request, kind)[1] for kind in templates.ANSWERS]
        letters += [templates.final_notice(profile, broker, law, request)[1]] if laws.REGULATOR[law][0] else []
        if request.get('partial_body'):
            letters.append(request['partial_body'])
    return letters


def without_our_words(text, letters):
    """The reply with our sentences taken out, wherever they are quoted and however they are marked (>) or rewrapped.
    A sentence is matched word for word, whatever stands between the words: a helpdesk that re-spaces a quote ("above ,
    say so") or swaps its quote marks still quoted us, and what is left would read as the broker's own words (issue 111)."""
    def flat(words):
        return ' '.join(str(words).lower().replace('’', "'").split())
    reply = flat(re.sub(r'(?m)^[ \t]*(?:>[ \t]?)+', ' ', str(text)))
    for letter in letters:
        for sentence in {flat(part) for line in str(letter).splitlines() for part in re.split(r'(?<=[.!?])\s+', line)}:
            words = re.findall(r'\w+', sentence)
            if len(sentence.split()) >= 3 and words:  # whole sentences only, never a stray word that could be part of theirs
                reply = re.sub(r'(?<!\w)' + r'\W+'.join(map(re.escape, words)) + r'(?!\w)', ' ', reply)
    return reply


SETTLED = {'done': 'it is deleted', 'no_record': 'they hold nothing on you'}  # what closes a request for good


# A confirmation can name one of the addresses a broker was given and say nothing of the rest: "your request for
# a****n@example.com is confirmed". The others may still be held, so they get one follow-up naming only them.
ALL_ADDRESSES = r'\b(?:the |all |each of the |every )?(?:other )?(?:e-?mail )?addresses (?:you (?:named|listed|gave|provided|sent)|in your (?:message|request|letter|email))|\ball (?:of )?(?:your|the) (?:e-?mail )?addresses\b|\beach (?:e-?mail )?address\b'

# A quoted letter starts with who sent it: "On 5 Dec, <you@example.com> wrote:", "From: you@example.com Sent: ...", and Outlook
# adds "You don't often get email from you@example.com". Their mail program wrote that line, not the broker, so the address in
# it is no answer about that address.
AN_ADDRESS = r'(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+'
QUOTED_SENDER = (r'\b(?:from|von|de|da|van|fra|från) ?: *(?:mailto:|[^:]){0,160}?' + AN_ADDRESS + r'(?:mailto:|[^:]){0,160}?'
                 r'\b(?:sent|date|to|gesendet|datum|envoyé|enviado|fecha|inviato|data|verzonden|sendt|skickat) ?:'
                 r'|' + AN_ADDRESS + r'[>\])]* *(?:wrote|a écrit|ha scritto|escribió|schreef|skrev) ?:'
                 r'|\b(?:schrieb|skrev|schreef) (?:mailto:|[^:]){0,120}?' + AN_ADDRESS + r'[>\])]* ?:'
                 r'|\bdon[\'’]?t often get e-?mail from ' + AN_ADDRESS)
# A mailing program's footer says where the mail went: "This email was sent to you@example.com". That is the address the
# reply was delivered to, not one the broker says it covered (issue 199).
SENT_TO = r'\bthis (?:e-?mail|message) (?:was|is|has been) (?:sent|intended|delivered) (?:only )?(?:to|for) ?[<\[(]?' + AN_ADDRESS


def names_address(text, address):
    """Whether the reply names this address, written out or masked the way confirmation pages do (a****n@example.com)."""
    local, _, domain = address.lower().partition('@')
    if not local or not domain:
        return False
    flat = str(text).lower()
    if re.search(r'(?<![\w.+-])' + re.escape(address.lower()) + r'(?![\w-]|\.[\w-])', flat):
        return True
    masked = re.escape(local[0]) + r'[*•x.]{2,}' + (re.escape(local[-1]) if len(local) > 1 else '') + '@' + re.escape(domain) + r'(?![\w-]|\.[\w-])'
    return bool(re.search(r'(?<![\w.+-])' + masked, flat))


def left_out(profile, theirs, original):
    """The addresses a confirmation leaves out: those it does not name, when it names some of them and not all.
    A reply naming none of them, or saying it covers every address given, leaves none out."""
    given, theirs = person.lookup_emails(profile), re.sub(QUOTED_SENDER + '|' + SENT_TO, ' ', ' '.join(str(theirs).split()), flags=re.I)
    # Only names still on the profile and already in the sent letter may go back out.
    listed = {line.split(': ', 1)[1].lower() for line in original.splitlines()
              if line.strip().startswith(('Email address: ', 'Other email address: '))}
    given = [a for a in given if a.lower() in listed]
    named = [a for a in given if names_address(theirs, a)]
    if len(given) < 2 or not named or len(named) == len(given) or re.search(ALL_ADDRESSES, str(theirs), re.I):
        return []
    return [a for a in given if a not in named]


def read_reply(state, ref, text, automatic=False):
    """Record a broker's reply and say what to do. Returns the answer to send, if there is one."""
    profile = person.need_profile(state)
    if not str(text).strip():
        raise errors.Oops('That reply is empty. Paste what the broker wrote.')
    given = str(ref or '').strip()
    ref = given or find_ref(state, text)
    if not ref:
        maybe = maybe_refs(state, text)
        raise errors.Oops('I cannot tell which request this reply is about. Give the reference: it is in the subject line and looks like req-1a2b3c4d. '
                          + ('The reply names a company you wrote to, so it may answer: ' + '; '.join(about(state, key) for key in maybe) + '.' if maybe else
                             'Looking the company up by name shows the references of your letters to it.'))
    request = state['requests'].get(ref)
    if not request:
        raise errors.Oops('No request with reference ' + ref + '.')
    text = str(text)[:READ_LIMIT]  # the reference was looked for in all of it; the rules read the first pages
    # Issue 113: a reference given by hand, for a reply that names only another broker's requests, is a mix-up of files
    # that would close the wrong request. One of the same broker's other requests is its own business.
    company = lambda key: (state['brokers'].get(state['requests'][key]['broker']) or {}).get('name', state['requests'][key]['broker'])
    named = [key for key in dict.fromkeys(re.findall(r'req-[0-9a-f]{8}', str(text).lower())) if key in state['requests']]
    if given and named and given not in named and all(state['requests'][key]['broker'] != request['broker'] for key in named):
        raise errors.Oops('This reply names ' + ', '.join(key + ' (' + company(key) + ')' for key in named) + ', not ' + given + ' (' + company(given) + '). '
                          'Nothing was recorded. Check that it is the right reply; if it does answer ' + given + ', take the other reference out of it and paste it again.')
    noted = ''
    broker = state['brokers'][request['broker']]
    if request['state'] == 'draft' and not broker.get('left_out'):
        # Issue 96: the letter went from the send page and nobody told the tool, or it went once and was redrafted to a
        # new address the broker gave (sent_at is set then). A reply naming the request says it reached them, so it is
        # recorded as sent (an earlier sent_at is kept; the deadline counts from today) and read like any other reply.
        tracker.mark_sent(state, [ref])
        noted = ' (It was still down as not sent. Their reply says it reached them, so it is recorded as sent now.)'
    theirs = without_our_words(text, our_letters(state, request))
    kind = classify(theirs, state.get('learned', ()), automatic, letter=request['body'], company=broker['name'])
    result = {'ref': ref, 'broker': broker['name'], 'kind': kind, 'meaning': MEANING[kind] + noted, 'answer': None}
    settled = SETTLED.get(request['state'])
    if request['state'] == 'suppressed' and tracker.opt_out_settles(request):
        settled = 'the opt-out was successful'
    if request['law'] == 'ley_7593' and kind in templates.ANSWERS and not settled:
        result['meaning'] += ' ' + laws.REGULATOR[request['law']][1]
    records.log(request, 'Reply: ' + kind + '.')
    if kind == 'bounced':
        request['bounced_to'] = broker.get('email')
    if kind == 'click_link' and not settled:
        if re.search(r'\b(?:verification|confirmation) link (?:has expired|is (?:invalid|expired)|no longer works)\b', theirs, re.I):
            result['meaning'] = 'The broker says the link no longer works.' + noted
        result['meaning'] += ' If the link fails, run "formproblem ' + ref + ' broken".'
    number = their_ref(text, theirs)
    if number and number != request.get('their_ref'):  # the first one stays theirs; a later one is kept in the log
        records.log(request, 'Their reference: ' + number + '.')
        request.setdefault('their_ref', number)
        result['their_ref'] = request['their_ref']
    if broker.get('left_out'):
        # Keep receipts for old requests without reopening a form, following a redirect or drafting an answer.
        if kind in ('done', 'no_record', 'suppressed', 'bounced') and not settled:
            request['state'] = kind
        result['meaning'] += ' This broker is off the list. No follow-up will be written.'
        return result
    if kind == 'unclear':
        result['meaning'] += ' Then teach me, so I read the next one myself: teach KIND "a few words from it". KIND is one of: ' + ', '.join(k for k in MEANING if k != 'unclear') + '.'
    # A mail domain anyone can sign up at says nothing about who holds an address there: for a broker at gmail.com, any
    # gmail.com address in a reply would pass for theirs, and the letter would go to a stranger. Such a new address is
    # left for the person to check.
    broker_domain = addresses.email_domain(broker.get('email'))
    broker_domain = '' if broker_domain in inbound.SHARED_MAIL else broker_domain
    named = [a for a in re.findall(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+', str(text).lower()) if kind == 'moved' and a != broker.get('email', '').lower() and broker_domain and addresses.plain_domain(a) == broker_domain]
    # "Contact the right team: sales@..., billing@..., privacy@..." names many; the privacy one is ours, not the first.
    moved = next((a for a in named if re.match(PRIVACY_INBOX, a)), named[0] if named else '')
    # Their newer word makes what waits to go to them out of date (issues 49 and 50): a new excuse gets its own answer, and
    # "done", "nothing held", a bounce or a new address leaves nothing to send. "Received", a link to click or a reply
    # nobody can read changes nothing, so the mail waiting for them stays.
    out_of_date = bool(moved) or kind in ('done', 'no_record', 'bounced') or kind in templates.ANSWERS
    if out_of_date:  # what they say now replaces it; it is set aside, never counted as sent
        records.clear_mail(state, lambda item: item['ref'] == ref, sent=False)
    if moved:  # only an address on the broker's own domain is believed; anything else could be anyone
        broker['email'] = moved
        mine = person.for_broker(profile, broker)
        if request.get('via') == 'form':
            request.pop('via', None)
            subject, body = tracker.write_letter(mine, broker, request['broker'], request['law'], ref, False, templates.APP_ALL in request['body'])
            request.update(subject=subject, body=body)
        request.update(state='draft', draft=outbound.write_draft(mine, moved, request['subject'], request['body'], ref, 'request'))
        result['meaning'] += ' The letter now goes to ' + moved + '. It is on your send page.'
    elif kind in templates.ANSWERS and settled:
        # They already reported an outcome. A demand or "use our form" after that is most often
        # their autoreply again; reopening would answer it, then send the final notice and list them for a complaint
        # about a request they closed. It is logged and changes nothing.
        result['meaning'] = ('They already said ' + settled + ', so this changes nothing and nothing is sent. '
                             'It is most likely their automatic reply again. If they really want more from you, answer them yourself.')
        records.log(request, 'Kept as ' + request['state'] + ': a later reply read as ' + kind + ' changes nothing.')
    elif kind == 'use_form' and request['state'] != 'form' and any(re.search(r'\bform submitted\b', line, re.I) for line in request['log']):
        # Their form already went in, so a second "use our form" reply changes nothing. Such a reply is often a new copy
        # of their autoreply, and a move back to the forms page asks for the form twice and restarts the clock.
        result['meaning'] = 'They point to their web form again, but it was already submitted, so nothing changes.'
    elif kind in ('use_form', 'bounced') and addresses.form_url(broker):
        # You are right here, so filling their form beats arguing about it by email: the form they named, not just their home page.
        if kind == 'use_form' and request.get('via') != 'form':
            request['email_body'] = request['body']
        request.update(state='form', via='form', body=templates.form_text(profile, request['law'], ref))
        link = formcheck.form_link(text, broker, person.for_broker(profile, broker), ref) if kind == 'use_form' else ''  # a link carrying your per-broker address is yours alone too
        if link:
            if link != request.get('form_url'):
                request.pop('form_check', None)
            request['form_url'] = link
        result['form'] = formcheck.request_form(state, request)
        result['meaning'] += ' It is on your forms page now: run "forms". If it fails, run "formproblem ' + ref + ' broken".'
        set_aside = formcheck.strangers_forms(text, broker) if kind == 'use_form' else []
        if set_aside:
            result['meaning'] += (' Their reply also links a Google Form (' + ', '.join(set_aside) + '). Anyone can make one and it is not the form their record names, '
                                  'so I left it off your forms page. If you know it is theirs, run "checkform ' + ref + ' ' + set_aside[0] + '" to see what it asks first.')
    elif kind in ('done', 'no_record', 'bounced'):
        # A receipt often repeats just the sender. Only an actual outcome can be partial.
        missing = (left_out(person.for_broker(profile, broker), theirs, request['body'])
                   if kind in SETTLED and request['state'] not in SETTLED and request.get('sent_at')
                   and broker.get('email') and request.get('via') != 'form'
                   and 'partial' not in request['answers'] else [])
        if missing:
            subject, body = templates.partial_letter(profile, broker, request, kind, missing)
            request['answers'].append('partial')
            request.update(state='answered', partial_body=body)
            result['meaning'] += ' They named only some of the addresses. One follow-up asks about the rest.'
            draft = records.queue(state, profile, broker, ref, 'answer-partial', subject, body)
            result['answer'] = {'to': broker['email'], 'subject': subject, 'body': body, 'draft': draft, 'kind': 'partial'}
            records.log(request, 'Asked about the remaining email addresses.')
        else:
            request['state'] = kind
    elif kind == 'suppressed' and request['state'] not in SETTLED:
        if tracker.opt_out_settles(request):  # a reminder not sent yet is not needed now
            records.clear_mail(state, lambda item: item['ref'] == ref, sent=False)
            request['state'] = 'suppressed'
            if telecom.is_tel(request['broker']):
                result['meaning'] = result['meaning'].replace(MEANING['suppressed'], TEL_OPTED_OUT, 1)
        elif request['state'] in ('sent', 'acknowledged', 'suppressed') or (request['state'] == 'answered' and any(k.startswith('form_') for k in request['answers'])):
            request['state'] = 'suppressed'
            result['meaning'] += ' The email request stays open for a deletion reply.'
    elif kind == 'received':
        request['state'] = 'acknowledged' if request['state'] == 'sent' else request['state']
    elif kind in templates.ANSWERS:
        if kind in request['answers'] or 'final_notice' in request['answers']:
            # They said it twice. One final notice, then the regulator.
            request['state'] = 'refused'
            if 'final_notice' in request['answers']:
                result['meaning'] += ' You already sent the final notice. See "chase" for where to complain.'
            elif laws.REGULATOR[request['law']][0]:
                subject, body = templates.final_notice(profile, broker, request['law'], request)
                request['answers'].append('final_notice')
                request['notice_due'] = clock.now() + laws.NOTICE_DAYS * clock.DAY
                draft = records.queue(state, profile, broker, ref, 'final-notice', subject, body) if broker.get('email') else ''
                result['answer'] = {'to': broker.get('email', ''), 'subject': subject, 'body': body, 'draft': draft, 'kind': 'final_notice'}
                records.log(request, 'Final notice written. They have ' + str(laws.NOTICE_DAYS) + ' days.')
            else:
                result['meaning'] += ' ' + laws.REGULATOR[request['law']][1]
        else:
            subject, body = templates.answer_letter(profile, broker, request['law'], request, kind)
            request['answers'].append(kind)
            request['state'] = 'answered'
            draft = records.queue(state, profile, broker, ref, 'answer-' + kind, subject, body) if broker.get('email') else ''
            result['answer'] = {'to': broker.get('email', ''), 'subject': subject, 'body': body, 'draft': draft, 'kind': kind}
            records.log(request, 'Answer written (' + kind + ').')
    return result
