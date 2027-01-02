"""Reading replies: what an excuse means, what to answer, and rules people teach it."""

import contextlib
import io
import re
import textwrap
import time
from pathlib import Path
from unittest import mock

from fuck_data_brokers import cli, clock, errors, inbound, laws, person, records, registry, replies, roster, storage, templates, tracker

from .support import FdbCase, timed_budget


class ReplyTests(FdbCase):
    def test_openpeoplesearch_still_accepts_opt_outs_after_discontinuing_search(self):
        self.person()
        registry.MORE_LIST = self.more
        key = 'more-openpeoplesearch'
        entry = registry.read_more()[key]
        self.assertEqual(entry['rights_url'], 'https://openpeoplesearch.com/Consumer')
        roster.take(self.state, {key: entry})
        sheet = tracker.prepare_forms(self.state, match='OpenPeopleSearch')[0]
        reply = 'OPT-OUT SUCCESS!\nYour data has been blocked from future sharing!'
        result = replies.read_reply(self.state, sheet['ref'], reply)
        self.assertEqual((result['kind'], sheet['state'], result['answer']), ('suppressed', 'suppressed', None))
        self.assertFalse(records.form_waiting(sheet))
        sheet['due_at'] = 1
        self.assertEqual(tracker.status(self.state)['by_state'], {'opted out, deletion unconfirmed': 1})
        self.assertEqual(tracker.status(self.state)['overdue'], 0)
        self.assertFalse(tracker.chase(self.state)['reminders'])
        later = replies.read_reply(self.state, sheet['ref'], 'Please submit your request through our privacy portal.')
        self.assertEqual((sheet['state'], later['answer']), ('suppressed', None))
        replies.read_reply(self.state, sheet['ref'], 'We have deleted your information.')
        self.assertEqual(sheet['state'], 'done')

    def test_suppression_leaves_a_deletion_letter_open_and_cannot_undo_a_deletion(self):
        request = self.sent_request()
        request['due_at'] = 1
        read = lambda text: replies.read_reply(self.state, request['ref'], text)
        read('Your data has been blocked from future sharing.')
        self.assertEqual(request['state'], 'suppressed')
        self.assertEqual(tracker.status(self.state)['overdue'], 1)
        self.assertTrue(tracker.chase(self.state)['reminders'])
        read('We have deleted your data and opted you out.')
        self.assertEqual(request['state'], 'done')
        read('Opt-out successful!')
        self.assertEqual(request['state'], 'done')
        self.assertFalse(records.unsent(self.state))

    def test_only_an_affirmative_opt_out_is_suppression(self):
        for text in ('Thank you for your request. Your data has been blocked from future sharing.',
                     'Re: deletion request\nYour opt-out request has been processed.', 'Your data has been suppressed.', 'Your request is complete. We have opted you out.',
                     'Your personal information was blocked from future sharing.', 'OPT OUT SUCCESS!'):
            self.assertEqual(replies.classify(text), 'suppressed', text)
        for text in ('Your data has not been blocked from future sharing.', 'If your data has been blocked from future sharing, contact us.',
                     'We are checking whether your record has been opted out.', 'Your data has been blocked from future sharing?',
                     'Your data has been blocked from future sharing only if you have completed verification.',
                     'We cannot confirm your record has been opted out.', 'Opt-out success rate is low.',
                     'You have been opted out of the sale of your information only if you have verified.',
                     'You have been opted out of the sale of your personal information?',
                     'Opt-out success! Click the link to confirm.', 'Your opt-out is pending.',
                     'We will send you a message once your data has been suppressed.', 'Your opt-out was not successful.'):
            self.assertNotIn(replies.classify(text), ('suppressed', 'done'), text)

    def test_replies_are_read_for_what_they_mean(self):
        cases = {
            'Your information has been deleted from our systems.': 'done',
            'We have removed your records and opted you out of future sales.': 'done',
            'We were unable to locate any records matching the information provided.': 'no_record',
            'To proceed, please send a copy of your government-issued photo ID.': 'wants_id',
            'Please submit your request through our privacy portal.': 'use_form',
            'This mailbox does not accept privacy requests by email.': 'use_form',
            'We need additional information to locate your record.': 'wants_details',
            'We are unable to process your request.': 'refused',
            'Your request has been denied.': 'refused',
            'Thank you for contacting us. We have received your request. Ticket 48213.': 'received',
            'Greetings from the support team.': 'unclear',
            # Replies that were once misread. A wrong "no record" would close a request that is still open.
            'We do not have sufficient information to verify your identity. Please provide additional information.': 'wants_details',
            'Your data will be deleted within 45 days.': 'received',
            'Your request cannot be completed at this time.': 'refused',
            'We have not deleted your data because we could not verify you.': 'refused',
            'Unfortunately your information cannot be removed.': 'refused',
            'We have no record of you in our systems.': 'no_record',
            'We do not hold any personal information about you.': 'no_record',
            'To opt out, please visit https://example.com/optout': 'use_form',
            'Please click the link below to verify your email address and confirm your request.': 'click_link',
            'Your information has been deleted. If you need additional information, contact us.': 'done',
            # Something that will happen later, or is not needed, is not what the reply says now.
            'We will be in touch once all necessary actions have been completed.': 'received',
            'We will contact you if we need any additional information.': 'received',
            'You do not need to fill in the opt-out form.': 'unclear',
            'It has not been completed yet. Our team will email you when it is done.': 'received',
            # ... and the rest of a reply still counts.
            'After review, your information has been deleted.': 'done',
            'If you want us to proceed, please send a copy of your passport.': 'wants_id',
            'Once you provide additional information, we will continue.': 'wants_details',
            'If you would like us to proceed please provide additional information so we can locate you.': 'wants_details',
            'You do not need to call us. Please submit your request through our privacy portal.': 'use_form',
        }
        for text, kind in cases.items():
            self.assertEqual(replies.classify(text), kind, text)
        self.assertEqual(set(replies.MEANING), {kind for kind, _ in replies.REPLY_RULES} | {'unclear'})

    def test_real_replies_that_were_misread(self):
        # An acknowledgement that was read as "done", which would have closed the request and stopped the reminders.
        acknowledgement = (
            'Hi, Thank you for contacting us. We\'re writing to confirm that we have received your privacy request and have '
            'begun processing it in accordance with applicable privacy regulations. Our team is now working on your request, '
            'and we will be in touch if we need any additional information from you or once all necessary actions have been '
            'completed. If you have any questions or need additional assistance, please feel free to contact us. '
            'Reference Code: 0000. Regards, Privacy Officer')
        self.assertEqual(replies.classify(acknowledgement), 'received')
        # A status update that was read as "use our form", though it says the form is not needed.
        status = (
            'Thank you for following up, and we apologize for the delay in getting back to you. Here is where your request '
            'stands. The deletion request we submitted for you on November 26 is on file with our Data Privacy team under '
            'reference #0000. It has not been completed yet, so your information can still appear on our site until it is. '
            'You do not need to submit another request or fill in the opt-out form. The request on file covers it. Our Data '
            'Privacy team will email you directly once it is completed, or if they need anything more from you to verify the '
            'request. We are closing this ticket only because your question has been answered. Your removal request itself '
            'stays open with the Data Privacy team under reference #0000.')
        self.assertEqual(replies.classify(status), 'received')
        # An address that is not read for requests, which names the right one after some explanation: read as "use our form".
        moved = (
            'Hello, Thank you for contacting us. Please note that this mailbox (privacy@broker1.example.com) is not monitored for '
            'Data Subject Requests (DSRs). To ensure your request is received and processed promptly, please submit your request '
            'through one of the following channels: Data Subject Requests (DSRs) Email: requests@broker1.example.com Web Form: Privacy Center')
        self.assertEqual(replies.classify(moved), 'moved')
        request = self.sent_request('california')
        self.assertEqual(replies.read_reply(self.state, request['ref'], moved)['kind'], 'moved')
        self.assertEqual(self.state['brokers'][request['broker']]['email'], 'requests@broker1.example.com', 'the letter goes to the address they named on their own domain')
        # An autoreply that points to the broker's portal, read as "wants more details" because it offers further details.
        portal = (
            'THIS EMAIL RESPONSE IS AN AUTOREPLY. Thank you for contacting us. THIS EMAIL INBOX IS NOT MONITORED REGULARLY. '
            'IF YOU REQUIRE ACTION, PLEASE DO THE FOLLOWING: To ensure efficient processing of any request please utilize the '
            'appropriate link provided below to access our submission portal for the type of request you would like to make. '
            'If you would like to make a data deletion request, please click here. If you require further details regarding '
            'the type of request you would like to make or for general matters, please visit our Privacy Policy.')
        self.assertEqual(replies.classify(portal), 'use_form')
        for offer in ('For more information, please see our privacy policy.', 'For further details about our practices, visit our site.'):
            self.assertNotEqual(replies.classify(offer), 'wants_details', offer)
        for demand in ('If you want us to process this request please provide your full address and date of birth.',
                       'If you require us to delete your data please provide the email address associated with your account.',
                       'For further details on your request we will need your date of birth and postal address.'):
            self.assertEqual(replies.classify(demand), 'wants_details', demand)  # no comma to stop at, and still a demand
        # Replies from a run of several hundred brokers that were read as "unclear", "done" or "refused".
        # Each is a broker's own wording, trimmed, with names taken out.
        samples = {
            'Privacy requests sent by email are not processed. To opt out of the sale or sharing of your personal information, or to ask us to delete or show you your information, please use one of these two methods.': 'use_form',
            'This email address is dedicated to customer service inquiries and is not intended for privacy-related requests. We do not accept privacy requests submitted via email.': 'use_form',
            'We do not accept data requests through email. For data deletion requests you must submit through the privacy portal.': 'use_form',
            'To complete your request, please use our self-service removal form here.': 'use_form',
            'If you wish to make a personal information request, please use our Personal Information Request Form. That form is the designated method that we use.': 'use_form',
            'If you believe we have collected personal data on you, and would like it removed, please complete a request for removal by completing this form.': 'use_form',
            'In order to help you with your data rights request, you must fill out the following form.': 'use_form',
            'Please complete this Data Subject Request Form. We cannot process your request until we have received the completed form.': 'use_form',
            'You can exercise your privacy rights under applicable law, including GDPR, using our Privacy Choices Portal.': 'use_form',
            'Result. No record was found. We hold no personal data relating to the details you provided.': 'no_record',
            'A search based on your name, email and phone number has provided no results.': 'no_record',
            'We do not hold any information associated with your name, email, phone, address or other directly-identifiable information you may have provided.': 'no_record',
            'We have processed your data request, and we were unable to find any data matching your request in our records as of this date.': 'no_record',
            'Your privacy request is complete. We did not find your information in our records. We added the contact details you provided to our suppression list.': 'no_record',
            "Thanks for reaching out! We'll review your request and follow-up if necessary.": 'received',
            'Thanks for getting in touch with us. We aim to get back to all of our customers within 24 hours.': 'received',
            'Your request has been successfully submitted. Your Request ID is shown below.': 'received',
            'If you are asking us to delete your personal data, we can confirm that we will delete all personal data associated with your email.': 'received',
            'If you are a US resident writing about your rights under state privacy laws, you should submit your request using our webforms. More information about our privacy policies can be found at: https://example.com/privacy/.': 'use_form',
            'To submit a request to opt out, delete, or access personal information, please use our online privacy request form. All other fields are optional, though providing additional identifiers helps us locate and match your information.': 'use_form',
            'Thank you for submitting our online privacy request form. Your request has been received and will be processed.': 'received',
            'We have received your request through our online privacy request form. Your personal information has been deleted.': 'done',
        }
        # And what those wider rules must leave alone: "we could not find you" followed by a demand is still the demand, so it
        # gets its answer; thanks for a form is a receipt; a contact form in a footer is not a demand; a deletion is still done.
        samples.update({
            'We were unable to locate any records matching the information you provided. Please provide your date of birth and current address so we can search again.': 'wants_details',
            'We could not locate any records for you. To proceed, please send a copy of your government-issued ID.': 'wants_id',
            'We have processed your request. Unfortunately we could not find you; please provide your date of birth.': 'wants_details',
            'Thank you for completing our request form. Your ticket number is 12345.': 'received',
            'We have received your request and will respond within 45 days. Please do not reply to this email; for questions please use our contact form.': 'received',
            'You can use the form on our website or reply to this email, whichever you prefer. We have received your request.': 'received',
            'We have processed your request. Your data has been deleted. We could not find you on our marketing list.': 'done',
            # A portal's answer that also asks for "additional information" names its form as the way to give it (issue #55).
            'To process your request we need additional information. You must fill out the following form: Data Rights Request Form.': 'use_form',
        })
        for text, kind in samples.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_a_receipt_that_warns_or_invites_is_not_a_refusal_or_a_demand(self):
        # A broker's automatic receipt, trimmed, names taken out: read as "refused" for its warning about not replying.
        receipt = (
            'We received your privacy request. We received your request regarding information in our systems. This message does '
            'not confirm whether we hold any information about you. Verification. To protect people from unauthorized requests, '
            'we first confirm that a request is yours. You may receive a separate email asking you to confirm control of the email '
            'address, profile, or other identifier you gave us. Please reply within 15 days. If you do not, we will be unable to '
            'complete the request, but you are welcome to resubmit at any time. If you did not make this request, you can ignore these emails.')
        self.assertEqual(replies.classify(receipt), 'received')
        # A support ticket's receipt: read as "wants more details" for inviting more.
        ticket = (
            'Please type your reply above this line. Hi, We have received your Ticket Request 000000 and we will get back to you after '
            'our review has been completed. If you have any additional information or context to add to your request below, feel '
            'free to reply to this thread. We will be in touch soon!')
        self.assertEqual(replies.classify(ticket), 'received')
        for text in ('If we do not hear from you within 30 days, we cannot process your request.',
                     'Without your reply we will be unable to complete the request.'):
            self.assertNotEqual(replies.classify(text), 'refused', text)
        # A refusal is still a refusal, conditional on where you live or not, and so is a request already closed for want of an answer.
        for text in ('If you do not reside in California, we cannot honor your request.',
                     'We cannot process your request. If you do not agree, you may contact our regulator.',
                     'Your request was closed without a response from you and cannot be completed.'):
            self.assertEqual(replies.classify(text), 'refused', text)
        self.assertEqual(replies.classify('If you have additional information, please provide your date of birth and address.'), 'wants_details')

    def test_more_ways_of_saying_nothing_is_held(self):
        # Brokers' own wording, trimmed, names taken out: read as "unclear" or "received", so the request stayed open.
        for text in (
            'In response to your GDPR request: we have checked our systems and the e-mail address provided in your request does not exist in our database. There is nothing to erase.',
            'Please disregard my previous message. After further review, we do not maintain consumer data for anyone outside of the United States. Otherwise, we do not have any of your information on file.',
            "We searched for you and didn't find any records.",
            'We don’t see any profile for you on our site.',  # at a people-search site the profile is the listing
        ):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # ... and what they must leave alone.
        for text, kind in {
            'We do not have any of your information on file yet. Please provide your date of birth so we can search.': 'wants_details',
            'We did not find any records under that email. Please send a copy of your passport.': 'wants_id',
            'Your data has been deleted. It no longer exists in our database.': 'done',
            # No account is not no data: a listing needs no account, and a refusal or a form behind it still counts.
            'We do not see any account associated with your email address, so we cannot verify your identity or process your request.': 'refused',
            "We don't see any account in your name. Your request has been denied because we only honour requests from account holders.": 'refused',
            "We don't see any account associated with this email. To remove your listing, please use our opt-out page.": 'use_form',
            'Thanks for reaching out! I have looked up your name and both email addresses and don’t see any account on our end.': 'unclear',
            # Asking you to look is not saying nothing is held, and a reference number that does not exist is not you.
            "Please search our site. If you don't see any records about you, there is nothing for us to remove.": 'unclear',
            'The reference number you quoted does not exist in our system. Please submit your request through our privacy portal.': 'use_form',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_four_more_ways_of_saying_nothing_is_held(self):
        # Brokers' own wording, trimmed, names taken out: each was read as "unclear" or "received".
        for text in (
            'Our DMP does not contain data attached to this personal identifier. To submit a verified request based on other identifiers please complete the flow at our opt-out page.',
            "Hi We don't have any data about you",
            'Hi, we did not identify any personal data connected to the information you provided, so there is nothing to erase and no processing to stop on our side. '
            'If you have specific reasons to believe that we hold your data, please send us the details and we will check further.',
            'We searched our records against the identifiers you provided. Based on the information provided, we do not have a record of the consumer identified in your request.',
        ):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # A record of your request, problems they did not find, or a message that held no data says nothing about what
        # they hold on you. Read as nothing held, each would close a request that is still open.
        for text in ('We do not have a record of your previous request. Please send it again.',
                     'We do not have a record of you contacting us before.',
                     'This form does not contain any data fields for your address.',
                     'We did not identify any problems with your request, and we will now delete your data within 45 days.',
                     'We did not identify any issues with the form you submitted; your data will be processed within 30 days.',
                     'We could not identify you based on the information you provided.',
                     'The attachment did not contain any personal data about the requester, so we cannot verify you.',
                     'Our system does not contain any information about the request you mention.',
                     'We do not have a record of the consumer request you sent; please submit it through our portal.',
                     'We do not have a record of the individual request you mention.',
                     "We do not have a record of this person's previous request.",
                     'We received your request. Our team did not identify any records yet; the search takes up to 30 days.',
                     'We do not have any information about your request yet; we will respond within 45 days.',
                     'We do not have any data about you yet because your request is still being processed.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)

    def test_a_demand_after_deleted_or_nothing_held_reopens_nothing(self):
        # A broker confirmed the deletion, then its autoreply said "not sufficient information" again. Read as a fresh
        # demand, that reopened the request: an answer, then a final notice, then "chase" listed it for a complaint.
        demand = 'Thank you for the privacy request. We do not have sufficient information to complete your request.'
        for closing, settled in (('This confirms that we have completed the privacy request. The personal information has been deleted from our systems.', 'done'),
                                 ('We were unable to locate any records matching the information provided.', 'no_record')):
            request = self.sent_request('california')
            ref = request['ref']
            self.assertEqual(replies.read_reply(self.state, ref, closing)['kind'], settled)
            for again in (demand, demand, 'Please submit your request through our privacy portal.'):
                result = replies.read_reply(self.state, ref, again)
                self.assertIsNone(result['answer'], again)
                self.assertEqual(request['state'], settled, again)
            self.assertEqual(request['answers'], [])
            self.assertNotIn(ref, [item['ref'] for item in self.state['mail']])
            self.assertTrue(any('changes nothing' in line for line in request['log']))
        # Before a request is closed, a demand is still answered.
        request = self.sent_request('california')
        self.assertIsNotNone(replies.read_reply(self.state, request['ref'], demand)['answer'])

    def test_saying_we_did_not_ask_is_not_asking(self):
        # Brokers' own wording, trimmed, names taken out. Each was read as the demand it denies, and got a letter about
        # an ID or details nobody had asked for, then a final notice.
        for text, kind in {
            'Hello, We have not asked for any additional information. We processed and completed your request. We found no record matching the details you provided.': 'no_record',
            'The portal does not require government-issued identification. Please submit your request through our privacy portal.': 'use_form',
            "We didn't ask for your passport. Your data has been deleted.": 'done',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        # A broker that quotes the letter back to deny it: whatever it is, it is not a demand for ID.
        quoted = ('Your message also states that we required a government identity document. We do not require government '
                  'identification to submit a privacy request. Alternatively, the request may be submitted through our Data Rights Portal.')
        self.assertNotEqual(replies.classify(quoted), 'wants_id')
        # A demand is still a demand, after a denial or without one.
        for text, kind in {
            'We do not require a passport, but please provide your date of birth and address so we can locate you.': 'wants_details',
            'We do not require a notarized form. To proceed, please send a copy of your government-issued photo ID.': 'wants_id',
            'We do not require a notarized letter - please send a copy of your government-issued photo ID.': 'wants_id',
            'We do not require a notarized letter—please send a copy of your government-issued photo ID.': 'wants_id',
            'We do not ask for much: please send a copy of your government-issued ID.': 'wants_id',
            'We need additional information to locate your record.': 'wants_details',
            'We require a copy of your passport.': 'wants_id',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_for_more_information_see_our_policy_is_a_pointer_not_a_demand(self):
        # Brokers' own wording, trimmed, names taken out. Each was read as "wants more details" for a pointer to a
        # policy page, and the broker got an answer and then a final notice about details it never asked for.
        for text, kind in {
            'In order to process your privacy request, please fill out the appropriate form at the link below. We do not accept '
            'privacy requests via email. Please see our Privacy Policy for more information.': 'use_form',
            'Next Steps: 1. Complete the Data Subject Rights Request Form here. Please see the Common Room privacy statement for more information.': 'use_form',
            'Please submit your privacy request through our online Privacy Web Form. For more information about our privacy practices, '
            'please review our privacy policy.': 'use_form',
            'To opt out, please visit our opt-out page. For further information about the data we process and your rights, please view our privacy policy.': 'use_form',
            'This message confirms that we received your email. We check that the address you wrote from matches the address your '
            'request is about. If the addresses do not match or we need more information, we will reply to you.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        # A demand is still a demand.
        for text in ('We need more information to locate you. Please see our policy for the details we accept.',
                     'For further details on your request we will need your date of birth and postal address.',
                     'If you want us to delete it we need additional information to locate you.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)

    def test_a_pointer_to_information_is_not_a_demand_for_details(self):
        # Issue #199: a bare "additional information" read footers, pointers and denials as a request for more details,
        # hiding what the reply really said. It counts only when a verb asks for it.
        plunge = ('Effective immediately, your information has been suppressed from further sale or sharing. We are not '
                  'requesting any additional information, documentation, or verification from you at this time. '
                  'No further action is required on your part.')
        self.assertEqual(replies.classify(plunge), 'suppressed')
        for text in ('If you have any further questions or require additional information, please do not hesitate to contact our team.',
                     'If you require additional information, contact our support team.',
                     'We provide additional information about our policy below.',
                     'For more information, please send an email to our support team.',
                     'If you need further details, reply to this message.',
                     'Visit our privacy policy on our website for more information.',
                     'For further information regarding our data collection, see our privacy policy.',
                     'We have received your request. For more information see https://aka.ms/exosmtperr'):
            self.assertNotEqual(replies.classify(text), 'wants_details', text)
        self.assertEqual(replies.classify('This mailbox is not monitored. Please submit your request through our privacy portal. '
                                          'For more information about exercising your rights, visit international-regions.'), 'use_form')
        for text in ('We need additional information to locate your record.',
                     'We require some more details before proceeding.',
                     'Please provide us with additional identifiers.',
                     'Further information is required to locate your record.',
                     'Send more information to verify your identity.',
                     'Please provide additional information.', 'Please send further details.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)

    def test_shared_reply_examples_do_not_close_a_request_without_an_outcome(self):
        for text in ('To be removed from our commercial dataset, please visit our site.',
                     'Visit our privacy choices portal.'):
            self.assertEqual(replies.classify(text), 'use_form')
        for text in ('Just confirming that we got your request.',
                     'Your requests will be reviewed and processed separately.',
                     'We received your letter. You can also visit our privacy choices portal to track its status.'):
            self.assertEqual(replies.classify(text), 'received')
        for text in ('Incorporated first two already.', 'We have added the email addresses you provided to a privacy list.',
                     'Our records cover properties in the United States only.', 'We will promptly fulfill your request.'):
            self.assertNotIn(replies.classify(text), ('done', 'no_record', 'suppressed', 'refused'))
        self.assertEqual(replies.classify('Just confirming that we got your request. Please send a copy of your photo ID.'), 'wants_id')

    def test_form_redirects_in_the_passive_are_read(self):
        # The examples reported in #199 and contributed in #224 can follow a receipt.
        redirects = ('Catalist only accepts requests submitted via our Privacy Request Form .',
                     'This email address is not one of our designated methods for privacy requests.',
                     'Requests for deletion must be submitted separately through our portal.',
                     'The fastest way to have your request processed is through our self-service portal.',
                     'Privacy requests must originate via the self-service options on our website.')
        for text in redirects:
            self.assertEqual(replies.classify(text), 'use_form', text)
            self.assertEqual(replies.classify('Thank you for contacting us. ' + text), 'use_form', text)
        for text in ('Your request must be submitted through our portal.',
                     'This must be submitted via our form.'):
            self.assertEqual(replies.classify(text), 'use_form', text)
        # A portal that is only mentioned, or a request already submitted, is not a redirect.
        for text in ('The portal is available at https://example.com.',
                     'You can also reach us through the portal.',
                     'Requests submitted through our portal are processed within 30 days.',
                     'Your request has been submitted through our portal.'):
            self.assertNotEqual(replies.classify(text), 'use_form', text)
        for text in redirects:
            self.assertEqual(replies.classify(text + ' We also need a copy of your government-issued ID.'), 'wants_id', text)
            self.assertEqual(replies.classify(text + ' Click the verification link we sent.'), 'click_link', text)

    def test_unrelated_or_optional_portals_leave_a_receipt_alone(self):
        for note in ('We also accept requests submitted via our website.',
                     'We do not accept requests submitted through our portal.',
                     'This email address is not one of our designated methods for complaints about billing.',
                     'The fastest way to track its status is through our self-service portal.',
                     'The best way to contact support is through our help page.',
                     'The preferred way to reset passwords is through our admin portal.',
                     'The fastest way to see our response is via our website’s support page.',
                     'We process requests submitted via the online portal within 30 days.',
                     'If you need help, other requests must be submitted through our website.',
                     'For future requests, privacy requests must be submitted through our portal.'):
            self.assertEqual(replies.classify('We have received your request. ' + note), 'received', note)

    def test_confirmation_reminders_need_a_destination_for_the_confirmation(self):
        # Issues 199 and 251. A link to the privacy policy after a question is not a confirmation link.
        reminder = ('We have not yet received your confirmation. Please confirm within the next 4 days: '
                    'https://example.com/confirm If we cannot verify your request, we will still stop selling your data.')
        request = self.sent_request()
        result = replies.read_reply(self.state, request['ref'], reminder, automatic=True)
        self.assertEqual((result['kind'], result['answer'], request['state']), ('click_link', None, 'sent'))
        self.assertEqual(replies.classify('Please verify your request within 24 hours: <https://example.com/check>'), 'click_link')
        self.assertEqual(replies.classify('Please confirm your postal address by reply, see our policy at https://example.com.'), 'wants_details')
        self.assertEqual(replies.classify('Please verify your identity by uploading your passport at https://example.com.'), 'wants_id')
        self.assertNotEqual(replies.classify('Please confirm by replying to this message.'), 'click_link')

    def test_an_identity_form_is_for_the_person_to_fill_in(self):
        text = ('To protect your information, we need to verify your identity before processing your request. '
                'You can verify your identity by filling out the form located at https://example.com/request-for-removal-form/. '
                'We will respond pursuant to applicable law.')
        self.assertEqual(replies.classify(text), 'use_form')
        self.assertEqual(replies.classify('Please verify your identity by filling out the form at https://example.com.'), 'use_form')
        self.assertEqual(replies.classify('You can verify your identity at our privacy portal.'), 'use_form')
        self.assertEqual(replies.classify(text + ' Please provide a copy of your passport.'), 'wants_id')
        self.assertEqual(replies.classify('We were unable to verify your identity through our portal.'), 'refused')
        for note in ('We will verify your identity using the form you already submitted.',
                     'We have verified your identity.', 'You do not need to verify your identity by filling out a form.'):
            self.assertEqual(replies.classify('We have received your request. ' + note), 'received', note)

    def test_an_optional_marketing_link_does_not_answer_a_request_for_details(self):
        request = 'Please provide the information below that applies to you. '
        jobs = ('Job applicants: If you have applied for a position with us, please provide the e-mail address associated '
                'with your application. You may also view or edit information at https://jobs.example.com. ')
        option = 'If you only wish to unsubscribe from marketing e-mails, you may also use this link: https://example.com/unsubscribe.'
        self.assertEqual(replies.classify(request + jobs + option), 'wants_details')
        self.assertEqual(replies.classify('Thank you for contacting us. ' + option), 'received')
        self.assertEqual(replies.classify(option + ' Click this link to verify your request.'), 'click_link')
        self.assertEqual(replies.classify(request + 'You may also use this link to confirm your request.'), 'click_link')

    def test_a_broker_that_explained_its_request_gets_an_alternative(self):
        request = self.sent_request()
        for text in ('We require a full mailing address. Since our service involves direct mail marketing, we need the '
                     'mailing address associated with any correspondence to appropriately suppress future communication.',
                     'We were not able to find any data associated with the email address you provided. If you wish, we can '
                     'conduct an additional review. However, we will need your mobile phone number.'):
            result = replies.read_reply(self.state, request['ref'], text)
            self.assertEqual(result['kind'], 'wants_details')
            self.assertIn('a way to proceed without it', result['answer']['body'])
            self.assertIn('no matching record', result['answer']['body'])
            self.assertNotIn('which single further detail', result['answer']['body'])
            self.assertEqual(request['state'], 'answered')

    def test_a_pointer_to_a_page_stops_where_a_demand_or_a_receipt_starts(self):
        # A receipt that names a form or a portal is still a receipt, and a demand that also points to a page still asks.
        for text, kind in {
            'We have received your request and will complete the removal from our portal within 45 days.': 'received',
            'Your request is being processed. We aim to complete the review of your request form shortly.': 'received',
            'Please see the attached form for further details and reply with your date of birth and postal address.': 'wants_details',
            'For further information to locate you, please provide your postal address so we can review your request.': 'wants_details',
            'We need to review your request for additional information about your identity: please send your date of birth.': 'wants_details',
            'To process your request, we need your date of birth and address. Please see our privacy policy for more information.': 'wants_details',
            'Thank you for your request. If we need your date of birth, we will ask.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_if_you_would_like_further_information_see_our_policy_is_a_pointer_too(self):
        # A broker's own wording, trimmed, name taken out. It said nothing was held, then pointed to its policy in a long
        # sentence listing every right, and was read as "wants more details": the broker got an answer it never asked for.
        wave = ('Following a verification of our database, we can confirm that we do not hold any personal data relating to you. '
                'If you would like further information on how we process personal data, as well as the rights you have when your '
                'personal data is processed (right of access, right to object, right to withdraw consent, right to rectification, '
                'right to erasure, right to restriction of processing, the right to data portability and the right to lodge a '
                'complaint with the Data Protection Authority) and how to exercise them, please refer to our data protection policy.')
        self.assertEqual(replies.classify(wave), 'no_record')
        self.assertNotEqual(replies.classify('If you would like further information on how we process personal data, please refer to our '
                                             'data protection policy.'), 'wants_details')
        self.assertNotEqual(replies.classify('If you wish to receive further information about your rights, please visit our privacy notice.'),
                            'wants_details')
        # A demand is still a demand.
        for text in ('If you would like us to delete your data we need further information to locate you.',
                     'If you would like further information to be removed, please provide your postal address.',
                     'If you would like further information to be removed, please provide your postal address and see our policy.',
                     'We hold no data about you. If you wish to receive further details, please send your postcode and then consult our policy.',
                     'We require additional information before we can act. If you would like to know why, see our policy.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)

    def test_a_list_of_team_addresses_sends_the_letter_to_the_privacy_one(self):
        team = ('Thanks for reaching out! This inbox ( hello@{d} ) is not monitored. Please contact the right team below so we can help: '
                'sales@{d} - Plans and pricing. billing@{d} - Invoices. support@{d} - Technical issues. {inbox}@{d} - Privacy questions, '
                'account deletion, and data deletion requests. legal@{d} - Contracts.')
        ref = self.sent_request('california')['ref']
        request = self.state['requests'][ref]
        broker = self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        for inbox in ('privacy', 'data-privacy'):
            broker['email'], request['state'] = 'hello@' + domain, 'sent'  # the letter went to the general inbox
            result = replies.read_reply(self.state, ref, team.format(d=domain, inbox=inbox))
            self.assertEqual((result['kind'], broker['email']), ('moved', inbox + '@' + domain), inbox)

    def test_a_general_inbox_that_names_its_privacy_team_moves_the_letter(self):
        # Issue 173: AmeriList's automatic answer from the general mailbox Texas lists. Its last line carries the taught
        # "does not constitute confirmation" (received), which must not hide the address it names.
        reply = ('Thank you for contacting AmeriList. Please be advised that you have reached the incorrect email address for '
                 'privacy-related removal requests. All privacy inquiries, data removal requests, and opt-out requests should be '
                 'directed to our dedicated Privacy Compliance Department at: privacy.compliance@{d} Kindly resend your request to '
                 'the email address above to ensure it is received and handled by the appropriate department. Thank you for your '
                 'cooperation and understanding. Best regards, AmeriList Please note: This is an automated response and does not '
                 'constitute confirmation that your removal request has been processed.')
        request = self.sent_request('california')
        broker = self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        broker['email'] = 'info@' + domain  # the letter went to the general inbox
        result = replies.read_reply(self.state, request['ref'], reply.format(d=domain))
        self.assertEqual((result['kind'], broker['email'], request['state']), ('moved', 'privacy.compliance@' + domain, 'draft'))
        # A receipt that sends questions somewhere else moves nothing.
        for receipt in ('Thank you, we have received your request. Any questions should be directed to support@{d}.',
                        'We received your request and will respond within 45 days. Questions about this policy should be sent to legal@{d}.'):
            self.assertEqual(replies.classify(receipt.format(d=domain)), 'received', receipt)

    def test_a_mailbox_kept_for_legal_process_sends_the_letter_to_the_privacy_one(self):
        # Issue 245: Whitepages' registry mailbox answers that it now takes only legal process, that removal, deletion and
        # opt-out requests "are not processed through this inbox", and lists where they go. The issue quotes those words and
        # names the routes; the rest of each reply here is written around them.
        for reply in (
            'Thank you for your email. As of September 11, 2026, this inbox is used only for legal process, such as subpoenas and '
            'court orders. Removal, deletion and opt-out requests are not processed through this inbox. Privacy requests by email: '
            'privacyrequest@{d} Self-service removal: https://www.{d}/suppression-requests Help with removal: support@{d}',
            'Thank you for contacting us. Since September 11, 2026 this address handles legal process only. Removal, deletion and '
            'opt-out requests are not processed through this inbox. Help with removal: support@{d}. Privacy requests: privacyrequest@{d}.',
            'Effective September 11, 2026, this mailbox is reserved for legal process. Requests for removal, deletion or opt-out are '
            'not processed through this inbox. For privacy requests, email privacyrequest@{d}.',
        ):
            request = self.sent_request('california')
            broker = self.state['brokers'][request['broker']]
            domain = broker['email'].split('@')[1]
            broker['email'] = 'legal@' + domain  # the letter went to the mailbox the registry lists
            self.assertEqual(replies.classify(reply.format(d=domain), automatic=True), 'moved', 'an autoresponder still moves it')
            result = replies.read_reply(self.state, request['ref'], reply.format(d=domain))
            self.assertEqual((result['kind'], broker['email'], request['state']), ('moved', 'privacyrequest@' + domain, 'draft'))
        # Without an address to send it to, it moves nothing.
        self.assertNotEqual(replies.classify('Removal requests are not processed through this inbox.'), 'moved')
        # Only toward a privacy mailbox: a form redirect with a help desk beside it, and a receipt with an address in its
        # footer, read as they did before.
        for text, kind in {
            'Deletion requests are not processed through this inbox. Please use our online form at https://www.example.com/privacy. '
            'For other questions contact support@example.com.': 'use_form',
            'Thank you. Privacy requests are not processed through this inbox. Please use our privacy portal. Example Inc, legal@example.com': 'use_form',
            'We have received your request and it is being processed. Requests are not processed through this account. Contact: support@example.com': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_we_got_it_and_it_is_pending_is_not_a_refusal(self):
        # A refusal refuses; "not yet" and "if we cannot" do not.
        for text in (
            'Thank you for contacting us. We have received your request and it is pending processing. If we are unable to verify the request, we will contact you.',
            'Your request has not been declined. It has not been processed yet and is being worked on within the time the law allows.',
            'We received your request. Your data has not been deleted yet; deletion will be completed within 45 days.',
            'We received your request. We are unable to complete your request within 45 days and need an additional 45 days to respond.',
            'Your request is under review and we will write to you when that review ends.',
        ):
            self.assertEqual(replies.classify(text), 'received', text)
        for text in (
            'We cannot process your request.',
            'Your request is denied because we could not verify your identity.',
            'We received your request. After review, it has been declined: this law does not apply to us.',
            'We are unable to honor requests that arrive by email on behalf of someone else.',
        ):
            self.assertEqual(replies.classify(text), 'refused', text)

    def test_a_promise_is_not_a_deletion_and_an_out_of_office_note_is_not_a_refusal(self):
        cases = {
            # Nothing is gone yet: the request stays open and is chased like any other.
            'Your request has been processed and your information will be removed from our systems within 30 days.': 'received',
            'We have processed your request. If present in our database, your record will be suppressed in the next update.': 'received',
            # It is gone, and the rest is about backups.
            'Your request has been processed. Your data has been deleted and will be removed from our backups within 90 days.': 'done',
            # Said plainly, in the past.
            'We deleted your personal information from our systems on 3 December.': 'done',
            'Your record was removed from our database and suppressed from future files.': 'done',
            'Your information has now been removed.': 'done',
            'Your record was not removed.': 'unclear',
            'We will write to you once your record was removed.': 'unclear',
            # The sender is away; that says nothing about the request.
            'Auto-Reply: your message\nThank you for your email. We are unable to process requests sent to this mailbox during the holiday closure.': 'received',
            'Automatic reply: Privacy request\nI am out of the office and cannot process email until Monday.': 'received',
            'We are unable to process requests of this kind.': 'refused',
            # Nothing held, a mailbox that takes no requests, a link with a clock on it, a law for somebody else.
            'Your email address was not found in our system.': 'no_record',
            'Thank you for your privacy request. Your personal information was not found on our platform.': 'no_record',
            'We looked for you and your details were not found on our site.': 'no_record',
            'We searched our records using the details you gave and nothing matched.': 'no_record',
            'This mailbox does not process privacy requests. Requests are accepted only through our request page or by phone.': 'use_form',
            'To finish your request, confirm it within 24 hours using the button below, or it will be cancelled.': 'click_link',
            'These rights apply only to residents of California. Because you live elsewhere, we will not be taking action on your request.': 'refused',
        }
        for text, kind in cases.items():
            self.assertEqual(replies.classify(text), kind, text)
        self.assertIn('expire', replies.MEANING['click_link'])

    def test_what_may_be_needed_or_a_later_email_will_say_is_not_what_happened(self):
        # Issue 97: a condition said in the passive was read as a demand, and what a later email will confirm as done.
        for text, kind in {
            'If additional information is needed, we will contact you.': 'received',
            'You will receive a follow-up confirming the completion of your request, or if additional information is needed to verify your identity, we will reach out to you.': 'received',
            'If more details are required, we will reach out to you.': 'received',
            # ... a demand, said plainly or next to a condition, is still one,
            'Please provide additional information to verify your identity.': 'wants_details',
            'We need additional information. If more details are required, we will ask.': 'wants_details',
            'If more information is required, please send your date of birth and address.': 'wants_details',
            # ... and so is a deletion said now, with or without a confirmation still to come.
            'We can confirm that your record has been opted out.': 'suppressed',
            'Your record has been opted out. We will send you a confirmation email.': 'suppressed',
            'Your data has been deleted, and you will receive an email confirming this.': 'done',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('After you verify, we will send you an email confirming that the record you selected has been opted out.',
                     'We will send you an email confirming that your record has been opted out.',
                     "You'll receive an email once we confirm that your information has been removed."):
            self.assertNotEqual(replies.classify(text), 'done', text)

    def test_only_a_deletion_said_plainly_closes_a_request(self):
        # Issue 111: a wrong close stops the reminders and the complaint, so a denial, a hedge, a promise or a condition
        # is never read as done or as nothing held.
        for text, kind in {
            'We were unable to verify your identity, so no data was deleted.': 'refused',
            'We cannot confirm that your data has been deleted.': 'unclear',
            'Your data may have been removed already.': 'unclear',
            'Your request has been processed. We will delete your data in our next update.': 'received',
            'If we hold any records, they have been deleted.': 'unclear',
            'If you were in our database, you have been removed.': 'unclear',
            'We have processed your opt-out request. We retain your information for other purposes and have not deleted it.': 'refused',
            'We have no record of receiving your request.': 'unclear',
            'We did not find any records under this email. We cannot confirm whether we hold information under another email.': 'unclear',
            'If no records matching your information are found, there is nothing to delete.': 'unclear',
            # ... while a deletion or an empty search said plainly still closes it, with a condition about something else beside it,
            'We can confirm that your data has been deleted.': 'done',
            'Your data was deleted, if any existed.': 'done',
            'If you have any questions, contact us. Your data has been deleted.': 'done',
            'We could not find any records. If you believe this is wrong, reply to this email.': 'no_record',
            'We have no record of you in our systems.': 'no_record',
            # ... and how to ask next time is not the answer to this request (PR 105).
            'Your personal information has been deleted. For any future request, please use our online privacy request form.': 'done',
            'We have received your request. For future requests, please use our online form.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        # A rule someone taught reads the same words as the built-in rule for its meaning, so it cannot bring a later
        # email's promise back as a deletion, nor close a request a reply says was not deleted.
        taught = [['done', 'has been deleted'], ['no_record', 'any records under this email']]
        self.assertEqual(replies.classify('Your data has been deleted.', taught), 'done')
        self.assertNotEqual(replies.classify('We will send an email confirming that your data has been deleted.', taught), 'done')
        self.assertEqual(replies.classify('Nothing has been deleted yet, and nothing has been deleted from backups.', taught), 'unclear')
        self.assertEqual(replies.classify('We did not find any records under this email. We cannot confirm whether we hold any under another.', taught), 'unclear')
        # Our own reminder, quoted back by a helpdesk that re-spaced it and curled its quote marks, is still ours: what is
        # left is the broker's words, which say nothing yet.
        request = self.sent_request('california')
        profile, broker = self.state['profile'], self.state['brokers'][request['broker']]
        reminder = templates.reminder_letter(profile, broker, request['law'], request)[1]
        mangled = ' '.join(reminder.split()).replace(',', ' ,').replace("'", '’').replace('.', ' .')
        theirs = 'Thank you, we are still working on it.'
        left = replies.without_our_words(theirs + '\n\n' + mangled, replies.our_letters(self.state, request))
        self.assertNotIn('no record', left)
        self.assertEqual(replies.classify(left), replies.classify(theirs))

    def test_a_sale_opt_out_alone_is_not_a_deletion(self):
        # Issue 136: the letter asks for both, so a reply that confirms only the "do not sell" part closes nothing, and a
        # list of the request types they processed closes it only when the deletion is among them.
        for text, kind in {
            'Your Do Not Sell request has been processed.': 'suppressed',
            'We have processed your Do Not Sell request.': 'suppressed',
            'These are the request types we have processed: 1. Do not sell my personal information': 'suppressed',
            'These are the request types we processed: 1. Do not sell my personal information': 'suppressed',
            'You have been opted out of the sale of your personal information.': 'suppressed',
            'Your Do Not Sell request has not been processed yet.': 'received',
            'This does not constitute confirmation that your Do Not Sell request has been processed.': 'received',
            'Your Do Not Sell request has been processed. We will delete your data within 45 days.': 'received',
            'These are the request types we processed: 1. Delete my personal information': 'done',
            'These are the request types we have processed: 1. Do not sell my personal information 2. Delete my personal information': 'done',
            'We have processed your request to delete your data and your do not sell request.': 'done',
            'Your data has been deleted and you have been opted out of the sale of your information.': 'done',
            # Hiding a listing does not establish deletion of the underlying data.
            'Your listing has been opted out.': 'suppressed',
            'We have opted you out.': 'suppressed',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_coming_off_a_mailing_list_is_not_a_deletion(self):
        for text in ('Your email address has been removed from our mailing list.',
                     'You have been successfully removed from all of our marketing e-mail lists and will no longer hear from us.',
                     'We have removed you from our newsletter.',
                     'We removed your name and email address from our marketing communications.',
                     'Your number was deleted from our call list.',
                     'Your request has been completed. You have been removed from our mailing list.'):
            self.assertEqual(replies.classify(text), 'unclear', text)
        self.assertEqual(replies.classify('Your information has been removed from our direct mail list. We will process your deletion request separately.'), 'received')
        for text in ('We removed you from our mailing list and your data will be deleted within 30 days.',
                     'We removed you from our mailing list and will review your request to have your data deleted.',
                     'We removed you from our newsletter and deleted your data from our mailing list.',
                     'We removed you from our mailing list. Your data was not deleted.'):
            self.assertNotEqual(replies.classify(text), 'done', text)
        # a deletion said beside it, or that reaches past the list, still closes the request
        for text in ('We have deleted your personal data and removed you from our mailing list.',
                     'Your data has been removed from our databases and mailing lists.',
                     'You have been removed from our mailing lists and all other systems.',
                     'We have removed you from our newsletter. Your records have been erased.',
                     'Your deletion request has been completed. You have been removed from our mailing list.',
                     'Your data has been removed from our marketing database.',
                     'We removed you from our mailing list and deleted your data.',
                     'You were removed from our newsletter and your data deleted.',
                     'We have removed your information from our contact list and CRM.'):
            self.assertEqual(replies.classify(text), 'done', text)

    def test_what_you_gave_them_is_not_in_their_database(self):
        # Five brokers sent the first one word for word, and each was read as a receipt and left open.
        for text in ('Dear Sender, Thank you for your email. We would like to inform you that the information mentioned in your message cannot be found in our database. '
                     'There is no need to provide such information when submitting a request, unless we specifically ask you to do so.',
                     'Thank you for your request. The details you provided could not be found in our systems.',
                     'We have received your request. Your email address can\'t be located in our records.',
                     'Thank you for your request. Based on this search, we do not hold any personal data relating to you under these identifiers. It will be deleted afterwards.',
                     'Your request has been honored. We have checked our systems and we do not hold any of your data. Additionally, we have added your IDs to an exclusion list.'):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # About the letter, a condition, part of what they hold, or a sentence that goes on: none of these says nothing is held.
        for text in ('We have received your email. Information about your request cannot be found in our database.',
                     'Thank you for your email. Your request details cannot be found in our systems.',
                     'We have received your request. If your email address cannot be found in our database, we will let you know.',
                     'We have received your request. Your email address cannot be found in our database yet.',
                     'We have received your request. Your name cannot be found in our database of newsletter readers, and we are checking the others.',
                     'We have received your request. We do not hold any of your data beyond the retention period.',
                     'We have received your request. We do not hold any of your data in our marketing database.',
                     'We have received your request. We do not hold any personal data relating to you under these terms.'):
            self.assertEqual(replies.classify(text), 'received', text)
        self.assertEqual(replies.classify('Your email address cannot be found in our database. Please provide your full name and phone number.'), 'wants_details')
        self.assertEqual(replies.classify('We cannot confirm whether other records exist. The information you provided cannot be found in our database.'), 'unclear')

    def test_generic_or_provisional_search_results_leave_the_request_open(self):
        for text in ('Information cannot be found in our database.',
                     'Your name cannot be found in our database. We are checking other records.',
                     'The request details you provided cannot be found in our systems.',
                     'Your email address cannot be found in our database. We are checking other records.',
                     'Our search is ongoing. The details you provided cannot be found in our records.',
                     'The information mentioned in your message cannot be found in our database. We will check our archives.',
                     'We do not hold any of your data. We are still searching other systems.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        self.assertEqual(replies.classify('Your email address cannot be found in our database. Your request remains open.'), 'received')
        self.assertEqual(replies.classify('We are checking other records. Please provide additional information.'), 'wants_details')

    def test_a_longer_offer_to_check_a_new_identifier_needs_a_separate_no_match(self):
        result = 'We have no record that we can associate with the information you provided, so there is nothing for us to delete. '
        offer = ("If you would like us to check whether we hold data linked to your phone, please reply with your device's "
                 "advertising identifier (on most Android phones: Settings > Google > Ads). ")
        check = 'We will check our systems and process your request for any matching records.'
        closing = ' Otherwise, we are considering this request closed.'
        self.assertEqual(replies.classify(result + offer + check + closing), 'no_record')
        for text in (offer + check + closing, result + check, result + 'Please provide your advertising identifier. ' + check,
                     result + offer + check + ' Our investigation continues.',
                     result + offer + check[:-1] + ' and recheck our archives.',
                     result + offer + check + ' Your request remains open.'):
            self.assertNotIn(replies.classify(text), ('done', 'no_record'), text)

    def test_an_offer_to_check_what_you_send_is_not_a_search_going_on(self):
        # The first two are from real replies: the check waits for a phone number or an advertising ID the person may never send.
        for text in ('On the basis of the details in your request, we hold no record that can be linked to you. If you received a promotional SMS on an '
                     'Italian mobile number, reply to this email with that number and the date. We will check which campaign it belongs to.',
                     'We have no record that we can associate with the information you provided, so there is nothing for us to delete. If you would like us '
                     'to check whether we hold data linked to your phone, please reply with your device\'s advertising identifier. We will check our systems.',
                     'We do not hold any of your data. If you think we do, send us the link to the listing. We\'ll then review it.'):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # A check that waits for nothing from you, that comes after a sentence asking for nothing to check, or that is not the
        # next sentence, is a search going on. An offer does not hide a hedge or another search said elsewhere in the reply.
        for text in ('The information mentioned in your message cannot be found in our database. We will check our archives.',
                     'We hold no records about you. If you wish, send us the link, but your request remains open. We will check it.',
                     'We hold no records about you. If you wish, send us the link while we are still searching our records. We will check it.',
                     'We hold no records about you. If you wish, send us the link. We will review the remaining systems.',
                     'We hold no records about you. If you wish, send us the link. We will then check our archives.',
                     'We hold no records about you. Please provide your advertising identifier. We will check our systems.',
                     'The information you provided cannot be found in our database. If you have questions, reply to this email. We will review the remaining systems.',
                     'We do not hold any of your data. If you sent this request before, thank you. We will check our backups.',
                     'We do not hold any of your data. If you want, send us your phone number. Thank you. We will check our call records.',
                     'We do not hold any of your data. We are still searching other systems. If you send your phone number, we will check it too.',
                     'We do not hold any of your data. If you send your phone number, we cannot confirm whether it is listed. We will check it.',
                     'The information you provided cannot be found in our database. If anything is unclear, please reply using the link below. We will review the remaining systems.',
                     'The information you provided cannot be found in our database. If you need anything, reply to this email for more information. We will review the remaining systems.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        # A demand for details still reads as one, offer or not.
        self.assertEqual(replies.classify('The information you provided cannot be found in our database. Please send us your phone number. We will check it.'), 'wants_details')

    def test_have_not_found_says_nothing_is_held_unless_the_search_goes_on(self):
        # Issue 137: "have not found" is read as "did not find" was, but only when what was looked for follows the verb
        # and the sentence does not say the search continues. Read last, so a receipt, a demand or a hedge still wins.
        for text, kind in {
            'We did not find any records matching your details.': 'no_record',
            'We have not found any records matching your details.': 'no_record',
            'We have not found information in our databases that matches the details you gave.': 'no_record',
            'We have not been able to find any records matching your details.': 'no_record',
            'We were not able to locate any information about you.': 'no_record',
            'Following a search of our systems, we did not identify any personal data relating to you.': 'no_record',
            'We have not found a match yet. We will review the remaining data and contact you.': 'received',
            'We have not found any records. Your request remains open while we check our archive.': 'received',
            'We have not found any records yet and need more time.': 'unclear',
            'We have not found any records so far.': 'unclear',
            'We have not yet found any records.': 'unclear',
            'At this stage we have not found any records, and the search continues.': 'unclear',
            'We have not found your request in our records.': 'unclear',
            'We did not find your request in our records.': 'unclear',
            'We did not find your email in our inbox. Please resend it.': 'unclear',
            'We could not find any email address matching yours in our records.': 'no_record',
            'We did not find an email address matching yours in our database, so we hold no data about you.': 'no_record',
            "Thank you for your message. Our data is organised by professional email address and company domain, not by "
            "name, and we could not find an email address or phone number in the body of your message. Please reply with "
            "the email addresses and phone numbers you would like us to remove, written in the body of the email.": 'wants_details',
            'We did not find your request, but we did not find any records about you either.': 'no_record',
            'We have not found any records matching your details. To proceed, please send a copy of your government-issued ID.': 'wants_id',
            'We have not found any records. We cannot confirm whether we hold information under another email.': 'unclear',
            # "did not identify" beside a refusal or a demand is the refusal or the demand (issue 138)
            'Your email did not identify any personal data we could match, so we cannot verify you.': 'refused',
            'Your message did not identify any personal data. Please provide your full name and address.': 'wants_details',
            'We did not identify any problems with your request and will delete your data.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_rules_people_sent_in_from_issue_168(self):
        # Three of the eleven go in. "We will promptly fulfill your request" is a promise, so it is a receipt and not "done".
        for text, kind in {
            'Please resubmit using the form linked in our privacy policy.': 'use_form',
            'Acme has none of the personal data provided.': 'no_record',
            'Acme has none of the personal data provided. To search further, please send a copy of your ID.': 'wants_id',
            'We will promptly fulfill your request using the information you provided.': 'received',
            # Left out: "we only process verified requests" taught as click_link would hide an ID demand, and
            # "has been updated" taught as received would hide a refusal.
            'We only process verified requests. Please reply with a copy of your government-issued photo ID.': 'wants_id',
            'Our privacy policy has been updated. We cannot process requests sent by an authorized agent.': 'refused',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_an_auto_reply_that_says_it_confirms_nothing_closes_nothing(self):
        # Issue 138: an auto-responder said the request "has been processed" only to say it does not confirm that.
        for text, kind in {
            'Thank you. This automatic acknowledgement does not constitute confirmation that your request has been processed.': 'received',
            'This message does not confirm that processing has been completed.': 'received',
            'This is not a confirmation that your request has been completed.': 'unclear',
            'Your data has been deleted. This email does not constitute legal advice.': 'done',
            'Please click on the following link to continue.': 'click_link',
            'Your data has been deleted. To give feedback, please click on the following link.': 'done',
            'This mailbox is not a designated channel for data subject requests.': 'use_form',
            'We do not accept email as a submission method for privacy requests.': 'use_form',
            'Replies to this automated message are not reviewed.': 'received',
            'We have your message and are handling it.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_an_autoresponder_header_only_holds_back_a_refusal(self):
        refusal = 'We are unable to verify your identity, so we have denied your request. This request is now closed.'
        self.assertEqual(replies.classify(refusal), 'refused')
        self.assertEqual(replies.classify(refusal, automatic=True), 'received')
        # A machine's label says nothing about what the mail asks for or says it did.
        for text, kind in (('To continue, we need a copy of your government-issued photo ID. Please send a copy of your passport.', 'wants_id'),
                           ('To process your request please provide your date of birth and full postal address.', 'wants_details'),
                           ('Your information has been deleted from our systems.', 'done'),
                           ('Greetings from the support team.', 'unclear')):
            self.assertEqual(replies.classify(text, automatic=True), kind, text)

    def test_a_reply_it_cannot_read_is_taught_once_and_read_from_then_on(self):
        request = self.sent_request('california')
        odd = 'Your file is now in the purge queue with our vendor.'
        first = replies.read_reply(self.state, request['ref'], odd)
        self.assertEqual(first['kind'], 'unclear')
        self.assertIn('teach', first['meaning'])
        # What it is taught must be a meaning it knows and plain words that say nothing about the person.
        for kind, phrase in [('nonsense', 'purge queue'), ('unclear', 'purge queue'), ('received', 'queue'),
                             ('received', 'ticket 4471 purge queue'), ('received', 'write to sample@example.com please'), ('received', 'see example.com/optout page')]:
            with self.assertRaises(errors.Oops, msg=phrase):
                replies.teach(self.state, kind, phrase)
        # Each refusal says what was wrong, so a phrase that is only too long is not mistaken for one that names someone.
        with self.assertRaisesRegex(errors.Oops, 'that was 14'):
            replies.teach(self.state, 'received', 'please allow sufficient time for our team to verify your identity and process it')
        with self.assertRaisesRegex(errors.Oops, 'numbers, addresses and links'):
            replies.teach(self.state, 'received', 'ticket 4471 purge queue')
        self.assertEqual(replies.teach(self.state, 'received', '  In the PURGE queue ')['share'], ['received: in the purge queue'])
        self.assertEqual(replies.read_reply(self.state, request['ref'], odd)['kind'], 'received')
        # Teaching the same words again changes the rule; it does not pile up.
        replies.teach(self.state, 'done', 'in the purge queue')
        self.assertEqual(replies.share(self.state), ['done: in the purge queue'])
        # What a person teaches is checked before the built-in rules.
        self.assertEqual(replies.classify('We have received your request.', [['refused', 'received your request']]), 'refused')
        self.assertEqual(replies.classify(odd), 'unclear')
        self.assertTrue(all(len(rule) == 2 and rule[0] in replies.MEANING for rule in replies.LEARNED))

    def test_newest_taught_rule_is_read_before_an_older_one(self):
        replies.teach(self.state, 'received', 'thank you for contacting us')
        replies.teach(self.state, 'done', 'has been deleted')
        reply = 'Thank you for contacting us. Your information has been deleted.'
        self.assertEqual(replies.classify(reply, self.state['learned']), 'done')
        # Shared rules are added in the same order: the newest rule is read first.
        with mock.patch.object(replies, 'LEARNED', [['received', 'thank you for contacting us'], ['done', 'has been deleted']]):
            self.assertEqual(replies.classify(reply), 'done')

    def test_a_taught_receipt_never_hides_what_another_taught_rule_asks(self):
        # Two shared rules in one automatic reply: whichever was added first, the receipt must not hide the form the
        # person still has to fill in, or a refusal. The phrases are the shipped ones, in both orders.
        form = 'Please use our online privacy request form. Replies to this automated message are not reviewed.'
        refusal = 'Our company does not collect personal information outside of the United States. This does not confirm that processing has been completed.'
        shared = [['use_form', 'please use our online privacy request form'], ['received', 'replies to this automated message are not reviewed'],
                  ['refused', 'does not collect personal information outside of the united states'], ['received', 'does not confirm that processing has been completed']]
        for order in (shared, shared[::-1]):
            with mock.patch.object(replies, 'LEARNED', order):
                self.assertEqual(replies.classify(form), 'use_form')
                self.assertEqual(replies.classify(refusal), 'refused')
        # The person's own receipt, taught after a form rule, gives way the same way.
        replies.teach(self.state, 'use_form', 'please send it through our portal')
        replies.teach(self.state, 'received', 'we have logged your message')
        self.assertEqual(replies.classify('We have logged your message. Please send it through our portal.', self.state['learned']), 'use_form')
        # A person's own receipt still comes before a shared rule: it is how they correct a shared rule that misreads.
        replies.teach(self.state, 'received', 'we are already processing it')
        offer = 'If you prefer, please use our online privacy request form. Otherwise we are already processing it.'
        with mock.patch.object(replies, 'LEARNED', shared):
            self.assertEqual(replies.classify(offer), 'use_form')
            self.assertEqual(replies.classify(offer, self.state['learned']), 'received')

    def test_a_bounce_a_moved_address_and_a_broker_that_said_done_long_ago(self):
        request = self.sent_request('california')
        ref, broker = request['ref'], self.state['brokers'][request['broker']]
        domain = broker['email'].split('@')[1]
        # An address somewhere else is never believed, whatever the reply says.
        elsewhere = replies.read_reply(self.state, ref, 'This mailbox is no longer monitored. Please write to privacy@somewhere-else.example instead.')
        self.assertEqual((elsewhere['kind'], request['state'], broker['email'].split('@')[1]), ('moved', 'sent', domain))
        # An address on the broker's own domain is, and the same letter is ready to go there.
        moved = replies.read_reply(self.state, ref, 'Please send your request to dsar@' + domain + ' instead. Thank you.')
        self.assertEqual((moved['kind'], request['state'], broker['email']), ('moved', 'draft', 'dsar@' + domain))
        self.assertIn(ref, [item['ref'] for item in records.unsent(self.state)])
        tracker.mark_sent(self.state, [ref])
        # A bounce is not silence to be chased: the request stops at "their address is dead", or moves to their form.
        bounce = 'Delivery Status Notification (Failure). Address not found. Your message was not delivered. Subject: ' + request['subject']
        self.assertEqual(replies.classify(bounce), 'bounced')
        # Issue 115: a mail server's bounce for a domain that no longer exists, in the words Postfix and Gmail use.
        for words in ('Undelivered Mail Returned to Sender', 'Host or domain name not found. Name service error for name=gone.example type=A: Host not found',
                      'Delivery to the following recipient failed permanently: privacy@gone.example'):
            self.assertEqual(replies.classify(words), 'bounced', words)
        self.assertEqual(replies.read_reply(self.state, '', bounce)['kind'], 'bounced')
        self.assertIn(request['state'], ('bounced', 'form'))
        self.assertEqual(tracker.chase(self.state)['reminders'], [])
        tracker.status(self.state)
        # A broker that said "done" is left alone for AGAIN_DAYS, then asked again with a new letter.
        request['state'] = 'done'
        self.assertNotIn(request['broker'], [r['broker'] for r in tracker.prepare(self.state, 999)])
        request['sent_at'] = clock.now() - (tracker.AGAIN_DAYS + 1) * clock.DAY
        again = [r for r in tracker.prepare(self.state, 999) if r['broker'] == request['broker']]
        self.assertEqual(len(again), 1)
        self.assertNotEqual(again[0]['ref'], ref)
        self.assertEqual(tracker.prepare(self.state, 999), [])
        for text, kind in {'Your information has been deleted. Questions? Write to privacy@example.com instead of replying.': 'done',
                           'This mailbox is not monitored. Please use our web form.': 'use_form',
                           'We have received your request and will respond within 45 days.': 'received'}.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_an_address_that_only_looks_like_the_brokers_is_never_written_to(self):
        """broker.com_x.elsewhere.example and broker.com + a Cyrillic а + .elsewhere.example start like the broker's domain,
        and are someone else's: a "moved" reply naming one once sent the whole letter there."""
        request = self.sent_request()
        broker = self.state['brokers'][request['broker']]
        address, domain = broker['email'], broker['email'].split('@')[1]
        for fake in ('privacy@' + domain + '_x.collector.example.net', 'privacy@' + domain + 'а.collector.example.net', 'privacy@' + domain + 'а'):
            found = replies.read_reply(self.state, request['ref'], 'This mailbox is no longer monitored. Please send your request to ' + fake + ' instead.')
            self.assertEqual((found['kind'], broker['email'], request['state']), ('moved', address, 'sent'), fake)
        found = replies.read_reply(self.state, request['ref'], 'This mailbox is no longer monitored. Please send your request to DPO@' + domain.upper() + ' instead.')
        self.assertEqual((broker['email'], request['state']), ('dpo@' + domain, 'draft'), 'their own domain is still believed')

    def test_the_brokers_own_number_for_a_request_is_kept_beside_ours(self):
        # Issue 115: brokers stamp their own number on a reply. It is kept on the request, so a follow-up or a complaint
        # can quote it. The first one stays; a later one goes in the log.
        for text, number in {
            'Ticket #48213: we received your request and will respond within 45 days.': '48213',
            'Thank you. Your request ID is DSR-10447.': 'DSR-10447',
            'Your request (12345) has been received and is being reviewed.': '12345',
            '[#REQ-237981] Re: Your privacy request': 'REQ-237981',
            'Case Number: 00123456. We will be in touch.': '00123456',
        }.items():
            self.assertEqual(replies.their_ref(text), number, text)
        # Not theirs: our own reference, a date, a code to verify you, a phone line, a request with no number, and a
        # number that is only in what we wrote.
        for text in ('Re: Deletion request req-1a2b3c4d', 'Reference: 2026-12-09', 'Please enter confirmation code 123456.',
                     'For your case, call 1-800-PRIVACY.', 'Your request has been received.'):
            self.assertEqual(replies.their_ref(text), '', text)
        self.assertEqual(replies.their_ref('Ticket 55555', 'thank you for writing'), '')
        request = self.sent_request('california')
        ref = request['ref']
        first = replies.read_reply(self.state, ref, 'Re: ' + request['subject'] + '\n\nTicket #48213: we received your request.')
        self.assertEqual((first['their_ref'], request['their_ref']), ('48213', '48213'))
        replies.read_reply(self.state, ref, 'Re: ' + request['subject'] + '\n\nCase 99887 was opened for your request.')
        self.assertEqual(request['their_ref'], '48213')
        self.assertTrue(any(line.endswith('Their reference: 99887.') for line in request['log']))
        self.assertIn('their number 48213', replies.about(self.state, ref))

    def test_a_reply_that_lost_its_reference_offers_the_requests_it_may_answer(self):
        # Issue 115: brokers rewrite subject lines, and the reference goes with them. What stays is the broker.
        request = self.sent_request()
        other = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [other['ref']])
        broker = self.state['brokers'][request['broker']]
        signed = 'From: Privacy Team <privacy@' + broker['email'].split('@')[1] + '>\nSubject: Your privacy request\n\nYour information has been deleted.'
        self.assertEqual(replies.maybe_refs(self.state, signed), [request['ref']])
        with self.assertRaises(errors.Oops) as caught:
            replies.read_reply(self.state, '', signed)
        self.assertIn('which request', str(caught.exception))
        self.assertIn('may answer: ' + request['ref'] + '  ' + broker['name'] + '  sent ', str(caught.exception))
        self.assertEqual(request['state'], 'sent', 'nothing is recorded until the person says which')
        # Its name in the letter it quotes counts, as whole words without the legal form; a longer name does not.
        self.assertEqual(replies.maybe_refs(self.state, 'Dear ' + broker['name'].upper() + ' LLC,\n> I am writing about'), [request['ref']])
        self.assertNotIn(request['ref'], replies.maybe_refs(self.state, 'Dear ' + broker['name'] + '9,'))
        # Its own mail domain comes before a name that a footer happens to carry.
        footer = signed + '\n\nFollow us: ' + self.state['brokers'][other['broker']]['name']
        self.assertEqual(replies.maybe_refs(self.state, footer), [request['ref'], other['ref']])
        # Between two names, a request still open comes before one already closed.
        both = 'Re: ' + broker['name'] + ' and ' + self.state['brokers'][other['broker']]['name']
        self.assertEqual(replies.read_reply(self.state, request['ref'], 'Your information has been deleted.')['kind'], 'done')
        self.assertEqual(replies.maybe_refs(self.state, both), [other['ref'], request['ref']])
        # A mail provider's domain says nothing about which company wrote, and a reply naming none offers nothing.
        roster.add_broker(self.state, 'Lister Of People', 'lister@freemail.example')
        lister = tracker.prepare(self.state, 1, 'Lister Of People')[0]
        tracker.mark_sent(self.state, [lister['ref']])
        self.assertEqual(replies.maybe_refs(self.state, 'From: someone@freemail.example'), [lister['ref']], 'its own domain, until many share it')
        with mock.patch.object(inbound, 'SHARED_MAIL', inbound.SHARED_MAIL | {'freemail.example'}):
            self.assertEqual(replies.maybe_refs(self.state, 'From: someone@freemail.example\n\nWe have deleted your data.'), [])
        self.assertEqual(replies.maybe_refs(self.state, 'We have deleted your data.'), [])
        with self.assertRaises(errors.Oops) as caught:
            replies.read_reply(self.state, '', 'We have deleted your data.')
        self.assertIn('Looking the company up by name', str(caught.exception))

    def test_a_reply_finds_its_own_request_and_an_empty_paste_is_refused(self):
        request = self.sent_request()
        other = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [other['ref']])
        text = 'Subject: RE: ' + request['subject'].upper() + '\n\nYour information has been deleted.'
        result = replies.read_reply(self.state, '', text)
        self.assertEqual((result['ref'], result['kind']), (request['ref'], 'done'))
        self.assertEqual(other['state'], 'sent', 'the other request is untouched')
        with self.assertRaises(errors.Oops) as caught:
            replies.read_reply(self.state, '', 'Your information has been deleted.')
        self.assertIn('which request', str(caught.exception))
        with self.assertRaises(errors.Oops):
            replies.read_reply(self.state, other['ref'], '   \n')
        reply = Path(self.folder.name, 'reply.txt')
        reply.write_text('About ' + other['ref'] + ': we found no records matching your details.', encoding='utf-8')
        storage.save(self.state)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['reply', str(reply)]), 0, 'a file alone is enough')
        self.assertEqual(storage.load()['requests'][other['ref']]['state'], 'no_record')
        # Issue 113: a reference given by hand loses to a reply that names only another broker's request: nothing is recorded.
        self.state = storage.load()
        mixed = 'Subject: RE: ' + self.state['requests'][request['ref']]['subject'] + '\n\nWe could not verify you, so your request is denied.'
        with self.assertRaisesRegex(errors.Oops, 'names ' + request['ref'] + r' \(Example Broker 1\), not ' + other['ref']):
            replies.read_reply(self.state, other['ref'], mixed)
        self.assertEqual(self.state['requests'][other['ref']]['state'], 'no_record')
        self.assertEqual(replies.read_reply(self.state, request['ref'], mixed)['kind'], 'refused', 'the reference it names is fine')
        # Long replies must still check Issue 113 references past READ_LIMIT before truncating for classification.
        padding = 'x' * (replies.READ_LIMIT + 100)
        long_mixed = 'We could not verify you, so your request is denied.\n' + padding + '\nSubject: RE: ' + self.state['requests'][request['ref']]['subject']
        with self.assertRaisesRegex(errors.Oops, 'names ' + request['ref'] + r' \(Example Broker 1\), not ' + other['ref']):
            replies.read_reply(self.state, other['ref'], long_mixed)
        self.assertEqual(self.state['requests'][other['ref']]['state'], 'no_record')
        long_with_both = 'Mentions ' + request['ref'] + ' first.\nWe found no records matching your details.\n' + padding + '\nOriginal ref: ' + other['ref']
        self.assertEqual(replies.read_reply(self.state, other['ref'], long_with_both)['kind'], 'no_record')

    def test_uk_searches_that_still_need_work_stay_open(self):
        for text in ('We do not hold you on our database as a customer. Our marketing team is checking its lists.',
                     'This mailbox does not hold any personal data. Your request has been forwarded.',
                     'We have been unable to find your original request in our records.',
                     'Your request has been actioned and your details will be removed within 28 days.',
                     'Here are the request types we processed: 1. Do not sell or share my personal information. Your deletion request is pending identity verification.'):
            self.assertNotIn(replies.classify(text), ('done', 'no_record'), text)
        self.assertEqual(replies.classify('If you believe we hold other information, please provide your postal address and postcode.'), 'wants_details')
        self.assertNotEqual(replies.classify('This inbox is not checked regularly. We will respond by 5 January.'), 'use_form')

    def test_uk_list_brokers_say_nothing_is_held_in_their_own_words(self):
        # Replies to UK GDPR letters from UK marketing-list brokers, trimmed, names taken out. Each was read as "unclear",
        # as "received", or as a demand for details, and a demand read into a closing reply gets an answer and then a
        # final notice sent to a broker that had already complied.
        for text in (
            'Thank you for the additional details. We can confirm that we do not hold you on our database.',
            'Based on the information you have provided, I can confirm we do not hold your personal data on our database.',
            'Thank you for providing your postcode. Having completed our searches, we can confirm that we do not hold any matching records. '
            'However, we have added your details to our suppression file. Could you please confirm whether you have received anything referencing us?',
            'We have now checked our consumer database using your name and postal address and do not hold any personal data about you.',
            'Thank you for your request. I can see no evidence of PII data processing based on the information supplied.',
            'Following our searches using the information provided, we have been unable to locate any matching personal data to erase.',
            'We have searched our records using the email addresses provided but have been unable to locate any records matching your details. '
            'If you would like us to investigate this matter further, please could you provide some additional information about the communication you received?',
            'I have conducted a reasonable search but I am unable to locate any records relating to the details provided. '
            'If you believe that we hold other information, please can you provide further information such as your address details.',
        ):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # Not finding you is not finding nothing, and a list they have not searched is not an empty one.
        for text in ('We have been unable to identify you from the information provided. Could you please provide your postcode?',
                     'We do not hold consumer email addresses, and a name alone is not enough to identify an individual.',
                     'We have searched our systems but have been unable to identify any matching records. As we mostly deal in postal '
                     'marketing, could you please provide your postcode to enable us to conduct further searches?',
                     'We do not hold any information about you on our business database. Our consumer database is postal only. '
                     'If you would like us to check it, please send us at least the first line of your address and your postcode.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)

    def test_a_postal_list_asks_for_a_postcode_and_that_is_a_demand_for_details(self):
        # A UK list broker keys its list on the postal address. Until it has one it has searched nothing.
        for text in ('We have searched our systems but have been unable to identify any matching records. As we mostly deal in postal '
                     'marketing, could you please provide your postcode to enable us to conduct further searches?',
                     'Would you mind providing your full postal address and postcode please as we master data at an address level.',
                     'Our database consists of names and addresses. To be able to confirm if we hold your details and to remove them, '
                     'we will require your full name, address and postcode.',
                     'We do not hold any information about you on our business database. Our consumer database is postal only. '
                     'If you would like us to check it, please send us at least the first line of your address and your postcode.',
                     'If you would like us to proceed please provide additional information so we can locate you.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)
        # Thanks for details, an offer to look again and a receipt's standing line ask for nothing.
        for text in ('Thank you for the additional details. We will be in touch.',
                     'Thanks for getting in touch with us. We have given your email a unique reference number. We aim to respond within 7 days. '
                     'If you have not already done so, please provide your full name, date of birth and full address as this may help us to resolve your query faster.',
                     'We have placed your details on our suppression list. If we reasonably need further information to confirm your identity, '
                     'the month runs from when we receive it.'):
            self.assertNotEqual(replies.classify(text), 'wants_details', text)

    def test_actioned_is_done_and_a_receipt_that_names_a_form_for_other_addresses_is_a_receipt(self):
        for text in ('Thank you for contacting us and requesting that we stop processing your personal information for future mailings. '
                     'I can confirm this was actioned on 10/12/2026. Please visit our Privacy Policy for further information about how we process your personal information.',
                     'Thank you for submitting your privacy request! Here are the request types we processed: 1. Please delete my personal information'):
            self.assertEqual(replies.classify(text), 'done', text)
        for text in ('Your request will be actioned within 28 days.', 'Once your request has been actioned, we will write to you.'):
            self.assertNotEqual(replies.classify(text), 'done', text)
        self.assertEqual(replies.classify(
            'We have received your Deletion request. Please note that each request only covers ONE email address. If you have more than one email '
            'address to submit, please submit an individual request per email using our webform. Otherwise, no action is necessary.'), 'received')
        self.assertEqual(replies.classify('Please submit your request using our webform.'), 'use_form')
        self.assertEqual(replies.classify(
            'THIS EMAIL IS AN AUTOMATED RESPONSE. PLEASE BE AWARE THAT THIS EMAIL INBOX IS NOT CHECKED FREQUENTLY. '
            'To submit a data deletion request, please click on the following link.'), 'use_form')

    def test_a_reply_to_a_letter_sent_by_hand_and_never_recorded_is_read(self):
        """Issue 96: the letter went from the send page's Gmail button and nobody told the tool, so the broker's reply was
        refused with "That letter has not been sent yet". A reply that names the request is proof that it went."""
        self.person()
        request = tracker.prepare(self.state, 1)[0]
        result = replies.read_reply(self.state, request['ref'], 'Thank you for contacting us. We have received your request.')
        self.assertEqual(result['kind'], 'received')
        self.assertNotEqual(request['state'], 'draft', 'recorded as gone, so it is chased and never offered again')
        self.assertTrue(request['sent_at'] and request['due_at'], 'the clock runs')
        self.assertNotIn(request['ref'], [item['ref'] for item in records.unsent(self.state)])
        # A letter redrafted to a new address the broker gave went out once already: its next reply is read too.
        moved = self.sent_request()
        broker = self.state['brokers'][moved['broker']]
        domain, sent_at = broker['email'].split('@')[1], moved['sent_at']
        replies.read_reply(self.state, moved['ref'], 'This inbox is no longer monitored. Please send your request to dpo@' + domain + ' instead.')
        self.assertEqual(moved['state'], 'draft')
        self.assertEqual(replies.read_reply(self.state, moved['ref'], 'Your information has been deleted.')['kind'], 'done')
        self.assertEqual(moved['sent_at'], sent_at, 'the day it first went out is kept')

    def test_our_own_letters_quoted_back_are_not_read_as_the_broker_speaking(self):
        for place in laws.PLACES:  # every law's letter; the last one's requests are cleared so the fixture's 30 brokers last for any number of places
            self.state['requests'].clear()
            request = self.sent_request(place)
            profile, broker = self.state['profile'], self.state['brokers'][request['broker']]
            law = request['law']
            ours = {'request': request['body'], 'reminder': templates.reminder_letter(profile, broker, law, request)[1], 'id refusal': templates.ID_WALL}
            ours.update(('answer to ' + kind, templates.answer_letter(profile, broker, law, request, kind)[1]) for kind in templates.ANSWERS)
            if laws.REGULATOR[law][0]:
                ours['final notice'] = templates.final_notice(profile, broker, law, request)[1]
            for name, letter in ours.items():
                quotes = {
                    'marked': 'On Mon, 30 Nov 2026 at 09:00, ' + profile['name'] + ' <' + profile['email'] + '> wrote:\n'
                              + '\n'.join('> ' + line for paragraph in letter.split('\n') for line in textwrap.wrap(paragraph, 60) or ['']),
                    'flattened': 'On Mon, 30 Nov 9:00 AM , ' + profile['name'] + ' <' + profile['email'] + '> wrote: ' + ' '.join(letter.split()),
                }
                for style, quote in quotes.items():
                    for theirs, kind in [('Thank you for your request. We are still working on it.', 'received'),
                                         ('Your information has been deleted from our systems.', 'done'),
                                         ('To proceed, please send a copy of your passport.', 'wants_id')]:
                        reply = theirs + '\n\n' + quote
                        self.assertEqual(replies.classify(replies.without_our_words(reply, replies.our_letters(self.state, request))), kind, place + ', ' + name + ' quoted ' + style + ': ' + theirs)
                    self.assertEqual(replies.classify(replies.without_our_words(quote, replies.our_letters(self.state, request))), 'unclear', 'our letter alone says nothing about the broker')
                    below = quote + '\n\nWe were unable to locate any records matching the information provided.'
                    self.assertEqual(replies.classify(replies.without_our_words(below, replies.our_letters(self.state, request))), 'no_record', 'an answer under the quote is read too')
        # A real ticket closure that quoted the whole letter after "wrote:" was read as a refusal, because the letter
        # asks for "the specific reason any part of this request is declined". The reference in the quote still finds it.
        self.state['requests'].clear()
        request = self.sent_request('us_other')
        closing = ('Dear Requestor, Thank you for submitting a deletion request. We have submitted your information into the '
                   'platform our organization uses to process data deletion requests. Once the deletion request is complete, you '
                   'will receive an automated notification. We are closing this ticket at this time but if you have any additional '
                   'questions or concerns, please do not hesitate to contact us. Kind regards, Privacy Team\n'
                   'On Thu, 26 Nov 3:41 PM , Avery <avery@example.com> wrote: ' + ' '.join(request['body'].split()))
        self.assertEqual(replies.classify(closing), 'refused', 'read whole, the quote is what decides')
        result = replies.read_reply(self.state, '', 'Subject: Re: Request Updated - ' + request['subject'] + '\n\n' + closing)
        self.assertEqual((result['ref'], result['kind'], result['answer']), (request['ref'], 'received', None))
        self.assertEqual(request['state'], 'acknowledged')

    def test_a_denied_demand_and_an_empty_search_close_the_request(self):
        # Wordings from brokers' replies. Each held nothing, or pointed to a form, and several got a letter arguing
        # about a demand or a refusal they had not made.
        for text, kind in [
            ('We were unable to locate any matching professional profiles. Our previous request for additional information was intended '
             'to assist in identifying any associated profiles. Your privacy request has not been refused, and you are not required to '
             'provide additional information.', 'no_record'),
            ('We were unable to locate any profile matching the identifying information you provided. Your request has not been refused, '
             'and no additional information or verification is required from you.', 'no_record'),
            ('The company is not asking you to provide any further information. As explained, the company does not hold any data relating '
             'to you in its database.', 'no_record'),
            ('We have received your request. Following our checks, we do not hold any personal data matching the identifiers you provided '
             '(email address).', 'no_record'),
            ('We therefore do not hold any data records in this regard that need to be erased. Further information on the information '
             'obligations under Article 13 of the GDPR is available at broker.example/info', 'no_record'),
            ('We conducted a reasonable search of our systems and the company was unable to locate personal information associated with the '
             'individual identified in your request. You may submit requests through the consumer privacy portals of our suppliers.', 'no_record'),
            ('Our team has received the information you submitted, and is unable to find that information in our databases.', 'no_record'),
            ('We did not identify any matching records in our current dataset. Providing additional information is not required for your '
             'recorded opt-out to remain in effect.', 'no_record'),
            ('Thank you for contacting us. We need to gather a few extra details to locate the record you are requesting to remove. Please '
             'respond with the information below: first and last name, city and state, link to the profile.', 'wants_details'),
            ('This address is not an approved method for submitting data privacy requests. Requests sent to this address cannot be '
             'processed. To submit a request, please follow the instructions in our privacy notice.', 'use_form'),
        ]:
            self.assertEqual(replies.classify(text), kind, text)

    def test_the_same_words_beside_a_demand_or_an_open_search_still_count(self):
        for text, kind in [
            ('No further information is required other than a copy of your passport.', 'wants_id'),
            ('You are not required to provide additional information, but please send a copy of your passport.', 'wants_id'),
            ('We were unable to locate a profile matching the provided information. Please respond with additional information such as '
             'your profile URL.', 'wants_details'),
            ('Our previous request for additional information was not answered.', 'wants_details'),
            ('We need further information about you, which can be found on your account page.', 'wants_details'),
            ('We have received your request. We do not hold any personal data for longer than needed.', 'received'),
            ('We have received your request. We do not hold any personal data relating to you other than your marketing profile.', 'received'),
            ('We have received your message but our team was unable to find your request in our records.', 'received'),
        ]:
            self.assertEqual(replies.classify(text), kind, text)

    def test_nothing_held_in_one_part_of_the_business_leaves_the_request_open(self):
        # A search of one database, product or country cannot settle the whole request.
        for text in ['We do not hold any personal data about you in our marketing database.',
                     'We do not hold any personal data relating to you in our UK systems, but our US affiliate may.',
                     'We do not hold any personal information concerning you in this particular product.',
                     'We do not hold any personal data matching you in our consumer files at this time.']:
            self.assertNotEqual(replies.classify(text), 'no_record', text)

    def test_a_link_to_click_is_explained_and_never_followed_or_answered(self):
        request = self.sent_request()
        result = replies.read_reply(self.state, request['ref'], 'Please click the link below to verify your email address.')
        self.assertEqual(result['kind'], 'click_link')
        self.assertIsNone(result['answer'])
        self.assertIn('never clicks links', result['meaning'])
        self.assertEqual(self.state['requests'][request['ref']]['state'], 'sent', 'the request stays open')
        expired = replies.read_reply(self.state, request['ref'], 'Your verification link has expired.')
        self.assertIn('formproblem ' + request['ref'] + ' broken', expired['meaning'])
        self.assertNotIn('click it yourself', expired['meaning'])
        self.assertFalse(records.unsent(self.state))

    def test_an_offer_to_search_another_email_does_not_hide_that_nothing_is_held(self):
        """PR #267: the link is only for giving them another address, so the reply still answers the request."""
        found = 'No records matching your request exist in our database. '
        for offer in ('If you wish to provide a work email, respond to this email or use the link below.',
                      'If you would like to provide another email address, please click the following link.'):
            self.assertEqual(replies.classify(found + offer), 'no_record', offer)
        for demand in ('Please verify your email using the link below to continue.',
                       'To complete your request, click the link below.',
                       'If you wish to provide a work email, click the link below to confirm your request.',
                       'If you wish to provide a work email to complete your request, use the link below.',
                       'If you wish to provide a work email, use the link below. Then click the link we send you.',
                       'If you wish to provide a work email, use the link below. You must also verify your email.'):
            self.assertEqual(replies.classify(found + demand), 'click_link', demand)
        self.assertNotIn(replies.classify('If you wish to provide a work email, use the link below.'), ('no_record', 'done'))

    def test_a_second_use_our_form_reply_after_the_form_went_in_changes_nothing(self):
        request = self.sent_request('california')
        ref = request['ref']
        self.state['brokers'][request['broker']]['rights_url'] = 'https://broker.example/privacy-request'
        portal = 'Please submit your request through our privacy portal.'
        self.assertEqual(replies.read_reply(self.state, ref, portal)['kind'], 'use_form')
        self.assertEqual(request['state'], 'form')
        tracker.mark_sent(self.state, [ref])
        self.assertEqual(request['state'], 'sent')
        due = request['due_at']
        again = replies.read_reply(self.state, ref, portal)
        self.assertEqual(again['kind'], 'use_form')
        self.assertIn('already submitted', again['meaning'])
        self.assertEqual((request['state'], request['due_at']), ('sent', due), 'it stays off the forms page and the clock keeps running')

        # If a reminder is already queued after the deadline, a repeated form redirect must not drop it.
        request['due_at'] = clock.now() - 1
        tracker.chase(self.state)
        self.assertEqual([m['label'] for m in self.state['mail']], ['reminder'])
        reminded = request.get('reminded')
        self.assertIsNotNone(reminded)
        third = replies.read_reply(self.state, ref, portal)
        self.assertEqual(third['kind'], 'use_form')
        self.assertIn('already submitted', third['meaning'])
        self.assertEqual([m['label'] for m in self.state['mail']], ['reminder'])
        self.assertEqual(request.get('reminded'), reminded)

    def test_a_newer_address_from_a_reply_outlasts_the_next_reading_of_the_list(self):
        # Every run reads the list again (roster.take). The address a reply named must not give way to the old one the
        # list still gives, or the letter goes back to the mailbox that sent it away, once a run.
        request = self.sent_request('california')
        key = request['broker']
        listed = dict(self.state['brokers'][key])
        domain = listed['email'].split('@')[1]
        reply = ('Please note that this mailbox is not monitored for Data Subject Requests (DSRs). Please submit your request '
                 'through one of the following channels: Data Subject Requests (DSRs) Email: requests@' + domain)
        self.assertEqual(replies.read_reply(self.state, request['ref'], reply)['kind'], 'moved')
        self.assertEqual(request['state'], 'draft')
        roster.take(self.state, {key: listed})
        self.assertEqual(self.state['brokers'][key]['email'], 'requests@' + domain, 'the list giving the old address again changes nothing')
        self.assertIn('To: requests@' + domain, Path(request['draft']).read_text(encoding='utf-8'))
        roster.take(self.state, {key: listed})
        self.assertEqual(self.state['brokers'][key]['email'], 'requests@' + domain, 'nor on the run after')
        # A list that has since changed the address itself is believed again.
        roster.take(self.state, {key: {**listed, 'email': 'dpo@' + domain}})
        self.assertEqual(self.state['brokers'][key]['email'], 'dpo@' + domain)
        self.assertIn('To: dpo@' + domain, Path(request['draft']).read_text(encoding='utf-8'))
        roster.take(self.state, {key: {**listed, 'email': 'dpo@' + domain}})
        self.assertEqual(self.state['brokers'][key]['email'], 'dpo@' + domain)

    def test_a_newer_address_that_bounces_gives_way_to_the_list_again(self):
        request = self.sent_request('california')
        key = request['broker']
        listed = dict(self.state['brokers'][key])
        newer = 'requests@' + listed['email'].split('@')[1]
        self.assertEqual(replies.read_reply(self.state, request['ref'], 'This mailbox is not monitored. Please send your request to ' + newer + ' instead.')['kind'], 'moved')
        tracker.mark_sent(self.state, [request['ref']])
        replies.read_reply(self.state, request['ref'], 'Your message to ' + newer + ' could not be delivered. The address was not found.')
        self.assertEqual(request['bounced_to'], newer)
        roster.take(self.state, {key: listed})
        broker = self.state['brokers'][key]
        self.assertEqual((broker['email'], 'moved_to' in broker, 'moved_from' in broker), (listed['email'], False, False), 'a dead address is not kept over the listed one')

    def test_moved_reply_preserves_alias_domain_and_clears_via_form_and_form_only_answer_skips_mail_queue(self):
        person.set_profile(self.state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california', alias_domain='optout.example.net')
        self.state['brokers']['b-1'] = {'name': 'Form Then Move LLC', 'email': 'old@move.example.com', 'website': 'https://move.example.com'}
        request = tracker.prepare(self.state, 1)[0]
        tracker.mark_sent(self.state, [request['ref']])
        replies.read_reply(self.state, request['ref'], 'Please submit your request through our privacy portal.')
        self.assertEqual(request['state'], 'form')
        self.assertEqual(request['via'], 'form')
        moved = replies.read_reply(self.state, request['ref'], 'This inbox is no longer monitored. Please send your request to dpo@move.example.com instead.')
        self.assertEqual(moved['kind'], 'moved')
        self.assertNotIn('via', request)
        self.assertEqual(request['state'], 'draft')
        self.assertIn('1798.105', request['body'])
        expected_from = 'From: form-then-move@optout.example.net'
        self.assertIn(expected_from, Path(request['draft']).read_text(encoding='utf-8'))
        self.assertIn(request['ref'], [i['ref'] for i in records.unsent(self.state)])

        # Form-only broker with empty email: answering a refusal does not queue an empty-To email.
        self.state['brokers']['form-only'] = {'name': 'Form Only Broker', 'email': '', 'website': 'https://formonly.example.com'}
        sheet = tracker.prepare_forms(self.state, 1, 'form only')[0]
        tracker.mark_sent(self.state, [sheet['ref']])
        refused = replies.read_reply(self.state, sheet['ref'], 'Please send a copy of your passport.')
        self.assertEqual(refused['kind'], 'wants_id')
        self.assertEqual(refused['answer']['to'], '')
        self.assertEqual(refused['answer']['draft'], '')
        self.assertEqual(self.state.get('mail', []), [])
        self.assertNotIn(sheet['ref'], [i['ref'] for i in records.unsent(self.state)])
        # Second refusal sets notice_due so chase waits 7 days before complaining.
        second = replies.read_reply(self.state, sheet['ref'], 'We still require your photo ID.')
        self.assertEqual(second['answer']['kind'], 'final_notice')
        self.assertEqual(second['answer']['to'], '')
        self.assertEqual(second['answer']['draft'], '')
        self.assertEqual(self.state.get('mail', []), [])
        self.assertIn('notice_due', sheet)
        self.assertEqual(tracker.chase(self.state)['complaints'], [], 'final notice still has its 7 days')
        sheet['notice_due'] = clock.now() - 1
        self.assertEqual([c['ref'] for c in tracker.chase(self.state)['complaints']], [sheet['ref']])

    def test_refusals_empty_search_wording_and_expunged_data_from_issue_199(self):
        # Exact sentences reported on issue 199, with the company and state replaced. Each read as "received" or
        # "unclear" before, so a refusal looked like a receipt and an empty search stayed open.
        for text, kind in {
            'We are rejecting your submission as Example State does not, yet, have privacy regulations in place.': 'refused',
            'We are rejecting your submission as Example State does not yet have privacy laws in place.': 'refused',
            'Thank you for contacting us. We are rejecting your submission as Example State does not, yet, have privacy regulations in place.': 'refused',
            'We reject your request.': 'refused',
            'We are refusing your request.': 'refused',
            'We do not currently possess any personal information associated with you.': 'no_record',
            'No data found based on the identifiers you provided.': 'no_record',
            'No information was found matching the details you provided.': 'no_record',
            'No data found in our systems for the identifiers you provided.': 'no_record',
            'Your information has been successfully expunged from our database.': 'done',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        # What these rules must leave alone: "not ... yet" about the request stays open whether or not a comma follows
        # it (only ", yet," is set aside as "currently"); a condition, denial or unconfirmed expunging is not done; and
        # an empty search that started "yet" or continues is not a closed one.
        for text in ('We are not rejecting your request. Your request has not been declined; it has not been processed yet, and is being worked on.',
                     'Your request has not been processed yet, and our team is still working on it.',
                     'Your request has not been deleted, yet, because it is in the queue.',
                     'We are unable to complete your request at this time, as we have not, yet, received your verification.',
                     'We will reject your request if it is incomplete.',
                     'We reject cookies you have not consented to.'):
            self.assertNotEqual(replies.classify(text), 'refused', text)
        for text in ('If your information has been expunged from our database, we will send you a confirmation.',
                     'We cannot confirm that your information has been expunged from our database.'):
            self.assertNotEqual(replies.classify(text), 'done', text)
        for text in ('We have received your request. We do not currently possess any personal information about your request.',
                     'No data was found yet based on the identifiers you provided.',
                     'We have received your request. No data was found based on the identifiers you provided, and the search continues.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)

    def test_an_honored_request_and_databases_owned_by_no_one_now_from_issue_199(self):
        # "Your request has been honored" read as "unclear", or as a receipt after a thank-you. A company that no longer
        # owns the databases read as a refusal, so the tool answered a refusal that never came. The company is made up.
        gone = 'Effective March 1, 2026, Example Marketing Services no longer owns, controls, or has access to the prior databases'
        for text, kind in {
            'Your request has been honored.': 'done',
            'Thank you for contacting us. Your request has been honored.': 'done',
            'Your privacy request has been honoured.': 'done',
            'We have honored your request.': 'done',
            gone + '. As a result, we are unable to process your request.': 'no_record',
            'Thank you for contacting us. ' + gone + ' and is therefore unable to process your request.': 'no_record',
            # A demand after it still wins, and a new address for the requests is still shown.
            'Your request has been honored in part. To complete it, we need additional information.': 'wants_details',
            'Your request has been honored. Please click the link below to verify your email.': 'click_link',
            'Your request has been honored and your information will be deleted within 30 days.': 'received',
            gone + '. Requests should be directed to privacy@example.com.': 'moved',
            # Not having someone's account is no reason to refuse them.
            'We no longer have access to your account, so we are unable to process your request.': 'refused',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('Your request has not been honored.', 'Your request will be honored within 45 days.',
                     'If we hold any information about you, your request has been honored.',
                     'Your request has been honored to the extent we hold data about you.',
                     'Your request to opt out of the sale of your personal information has been honored.',
                     'We cannot confirm that your request has been honored.',
                     'Your request has been honored. No data was deleted because we hold none.'):
            self.assertNotEqual(replies.classify(text), 'done', text)
        for text in ('We will no longer own the databases after the sale closes, so we are unable to process your request.',
                     'We no longer hold your data after 30 days.', 'We no longer use the records for marketing.',
                     'If we no longer own the databases, we will tell you.',
                     'We no longer own the databases. We are still checking our other systems.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)

    def test_a_broker_that_stopped_being_one_and_kept_nothing_from_issue_239(self):
        # A company that has stopped trading data and kept nothing from that business holds nothing on you. The reply read
        # as a receipt, so the tool waited and then chased a company with nothing left to delete. The company is made up.
        stopped = ('Example Caller Services has ceased operating as a data broker and no longer possesses personal information '
                   'collected or maintained in connection with its former data broker activities.')
        for text in (
            'Thank you for contacting us regarding your privacy request.\n\n' + stopped + ' Accordingly, we do not currently '
            'have personal information associated with those activities to sell, share, or otherwise make available.\n\n'
            'As a result, there is no additional action required from you with respect to your opt-out request.\n\n'
            'If you have any questions regarding this response, please contact us at privacy@example.com',
            stopped,
            'We have ceased operating as a data broker and no longer possess any personal information from that business.',
        ):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # Stopping is not deleting, and a demand beside it still wins.
        self.assertEqual(replies.classify(stopped + ' Please click the link below to verify your email.'), 'click_link')
        for text in ('We have ceased operating as a data broker. Your information will be deleted within 30 days.',
                     'We will cease operating as a data broker on January 1, 2027.',
                     'We have ceased selling personal information.',
                     'We have ceased operating as a data broker, but we still hold records from that business.',
                     'We no longer hold your personal information for marketing purposes.',
                     'We will no longer possess personal information from our data broker activities after the sale closes.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)

    def test_no_report_an_appeal_offer_a_questionnaire_and_a_lapsed_request_from_issue_199(self):
        # A company that keeps no report on you read as a refusal, and one with no record it could find read as a receipt,
        # because its offer to hear an appeal was taken for a search still going on. A questionnaire about how you dealt
        # with the company read as a link to click, and a request closed without action read as a receipt. Names made up.
        no_report = 'Based on the information you provided, Example Reports does not maintain any report related to you or that includes your personal information.'
        no_name = ('We do not have a name-based consumer record that can be located, deleted, or placed on a permanent suppression '
                   'list using the personal identifiers provided in your request.')
        for text, kind in {
            no_report: 'no_record',
            no_report + ' This is our final response and, unless we hear from you otherwise, will consider this matter closed.': 'no_record',
            no_name: 'no_record',
            no_name + ' If you believe this decision is in error, you may appeal by replying to this email explaining the basis '
                      'for your request. We will review your concerns and respond in writing.': 'no_record',
            'Please provide the information below that applies to your relationship or interaction with Example Consulting.': 'wants_details',
            'Thank you for your request. Please provide the following information so we can locate you.': 'wants_details',
            'Your deletion privacy request was not confirmed within 72 hours, so we have closed it without taking any action.': 'refused',
            # A search that goes on is still provisional, and a demand beside it still wins.
            'We did not find any records. We will review our other systems.': 'received',
            no_report + ' Please click the link below to verify your email.': 'click_link',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('We do not maintain any records of your request.',
                     'We do not maintain any report related to you for longer than 30 days.',
                     'We do not have a record that can be located yet using the identifiers you provided.',
                     'If we do not have a record that can be located using the identifiers you provided, we will tell you.',
                     'We do not have a record that can be located using the identifiers you provided. We are still checking our archives.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        for text in ('If it is not confirmed within 72 hours, we will close it without taking any action.',
                     'Your ticket has been closed without any further action required from you.'):
            self.assertNotEqual(replies.classify(text), 'refused', text)

    def test_data_deletion_processed_by_a_named_company_from_issue_199(self):
        processed = 'Example Reports has processed your data deletion request.'

        def read(text):
            return replies.classify(text, company='Example Reports, Inc.')

        for text in (processed, 'Thank you for contacting us. ' + processed):
            self.assertEqual(read(text), 'done', text)
        for text, kind in {
            processed + ' Please provide additional information.': 'wants_details',
            processed + ' We require a copy of your ID.': 'wants_id',
            processed + ' Please click the link below to verify your email.': 'click_link',
            processed + ' Please use our web form.': 'use_form',
            processed + ' Your records will be deleted within 30 days.': 'received',
        }.items():
            self.assertEqual(read(text), kind, text)
        for text in ('We will notify you once ' + processed, 'We cannot confirm that ' + processed,
                     'No one has processed your data deletion request.',
                     'Another Example has processed your data deletion request.',
                     'Example Reports, LLC has processed your data deletion request.',
                     'Example Reports has processed your data deletion request in part.',
                     'Example Reports has processed your data deletion request to the extent we hold records.',
                     'Example Reports has processed your data deletion request?',
                     processed + ' Your request is still pending.', processed + ' No data was deleted.'):
            self.assertNotEqual(read(text), 'done', text)

    def test_no_person_by_the_name_in_the_letter_from_issue_199(self):
        request = self.sent_request()
        ref = request['ref']
        sentence = 'We do not have an Avery Exampleton in our database.'
        self.assertNotEqual(replies.classify(sentence), 'no_record', 'no letter to compare the name with')
        self.assertEqual(replies.classify("We do not have a Robin O'Example in our database.",
                                          letter="  Full legal name: Robin O'Example\n"), 'no_record')
        self.assertEqual(replies.classify(sentence, [('received', 'in our database')], letter=request['body']), 'received')
        for text in ('We do not have a ticket in our database.', 'We do not have a customer account in our database.',
                     'We do not have a Taylor Exampleton in our database.', 'We do not have an Avery in our database.',
                     'If ' + sentence[:-1] + ', we will let you know.', sentence[:-1] + ' yet.',
                     sentence + ' We are still checking other systems.'):
            self.assertNotEqual(replies.read_reply(self.state, ref, text)['kind'], 'no_record', text)
        self.assertEqual(replies.read_reply(self.state, ref, sentence + ' Please provide your date of birth.')['kind'], 'wants_details')
        self.state['profile']['name'] = 'Taylor Exampleton'
        self.assertNotEqual(replies.read_reply(self.state, ref, 'We do not have a Taylor Exampleton in our database.')['kind'], 'no_record')
        result = replies.read_reply(self.state, ref, 'Thank you for contacting us. ' + sentence)
        self.assertEqual((result['kind'], request['state']), ('no_record', 'no_record'))
        self.assertEqual(replies.share(self.state), [])
        self.assertEqual(records.unsent(self.state), [])

    def test_an_erasure_the_company_states_and_a_ticket_receipt_from_issue_199(self):
        # "[Company] has now erased this data from its systems" read as unclear, and as "use our form" when an opt-out page
        # for the device data an email cannot reach came after it. A help desk's "we will begin this process and let you
        # know as soon as it has been completed" read as unclear. The company is made up.
        erased = 'We can confirm that Example Ads has now erased this data from its systems.'
        device = (' To opt out of the use of this data or request its deletion, please visit and follow instructions on our User '
                  'Rights and Opt-Out Page.')
        begun = 'Thank you for submitting! We will begin this process and let you know as soon as it has been completed'
        for text, kind in {
            erased: 'done',
            erased + device: 'done',
            'Thank you for your request. ' + erased + device: 'done',
            'Example Ads has already removed all of your personal information.': 'done',
            begun: 'received',
            begun + '.': 'received',
            # A demand beside the receipt still wins.
            begun + '. Please click the link below to verify your email.': 'click_link',
            begun + '. Please use our web form.': 'use_form',
            begun + '. Please provide your date of birth.': 'wants_details',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('You have removed this data from your profile.', 'Example Ads may have erased this data.',
                     'Example Ads will have erased this data by Friday.', 'Example Ads should have deleted the data.',
                     'Example Ads has removed your request from the queue.', 'If Example Ads has erased this data, we will tell you.',
                     'We cannot confirm that Example Ads has erased this data.', erased + ' No data was deleted from our backups.',
                     'Has Example Ads deleted your data?', begun):
            self.assertNotEqual(replies.classify(text), 'done', text)
        for text in ('We will begin the process once you verify your identity.', 'Once we receive your answer, we will begin this process.'):
            self.assertNotEqual(replies.classify(text), 'received', text)

    def test_processed_closes_nothing_that_still_asks_or_depends_on_what_they_hold(self):
        # "Processed" and "completed" name no deletion. They were read before any demand, so a reply that went on to ask
        # for an ID, a click or more details closed the request, and so did one that was processed only "if we hold" data.
        for text, kind in {
            'Your request has been processed. We require a copy of your government-issued ID.': 'wants_id',
            'Your request has been processed. Please click the link below to verify your email.': 'click_link',
            'Your request has been processed in part. Please provide your date of birth.': 'wants_details',
            'We have processed your request. To locate your records, we need additional information.': 'wants_details',
            'Thank you. Your request is complete. Click the link below to verify your email.': 'click_link',
            # What still reads as done.
            'Your request has been processed.': 'done',
            'Thank you for contacting us. Your request has been processed.': 'done',
            'We have completed your deletion request.': 'done',
            'Your request has been processed to the extent required by law.': 'done',
            'Your request has been processed. For any future requests, please use our web form.': 'done',
            'Your data has been deleted. To verify, we sent a verification link to your email.': 'done',
            'Your request has been processed and your record will be removed within 30 days.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('Your request has been processed to the extent we hold data about you.',
                     'Your request has been processed if we hold any data about you.',
                     'We have processed your request to the extent that we hold any of your information.',
                     'Your request has been completed, if we have any records about you.'):
            self.assertNotEqual(replies.classify(text), 'done', text)

    def test_a_demand_for_details_is_read_however_it_is_asked(self):
        # "Additional information" counts in a sentence that asks for it, whoever asks and in whichever voice.
        for text in ('Additional information is required to process your request.', 'Further information is needed to verify your identity.',
                     'We are requesting additional information to locate your records.', 'Please submit additional information so we can verify your request.',
                     'Without additional information we are unable to locate your records.', 'We must ask you for more information before we can act.',
                     'To locate your data, further identifiers are necessary.', 'Could you let us have some further details?',
                     'More information required: please confirm the state you live in.', 'Our privacy team needs more details before it can continue.',
                     'We have not received the additional information we requested.', 'Our previous request for additional information was not answered.',
                     'We need to verify your identity and require additional information.', 'We are waiting for more information from you.',
                     'Without more details, we could not find any records matching your email address.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)
        # A promise, an offer or a pointer beside the same words asks for nothing.
        for text in ('We will provide more information once the review is complete.', 'We need additional time to respond, and more information will follow.',
                     'If you require additional information, please contact us.', 'Please contact us for more information.',
                     'You may request more information about our practices at any time.', 'To request more information about how we use data, visit our help centre.',
                     'Any additional information you provide will be handled under our privacy policy.', 'You can find more information on how we share data with partners here.'):
            self.assertNotEqual(replies.classify(text), 'wants_details', text)
        self.assertEqual(replies.classify('We have received your request and will send you more details shortly.'), 'received')
        self.assertEqual(replies.classify('Thank you for the additional information. We have now deleted your record.'), 'done')

    def test_a_german_reply_that_found_nothing_holds_nothing(self):
        for text in ('Auf Grundlage der vorliegenden Identifizierungsmerkmale, konnten wir keinen aktiven, auf die u. g. Person eindeutig zuordenbaren Datensatz in unseren aktuell verarbeiteten Beständen feststellen. Mit freundlichen Grüßen',
                     'Zu Ihrer Person haben wir keine Daten gespeichert.',
                     'Wir haben zu Ihrer Person keine personenbezogenen Daten gefunden.',
                     'Es sind keine personenbezogenen Daten zu Ihrer Person gespeichert.',
                     'Wir konnten in unseren Systemen keine Daten zu Ihnen finden.'):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # A demand, a condition, a search still going on, one list only, or a sentence about the letter settles nothing.
        for text in ('Da Sie keine Anschrift angegeben haben, konnten wir keinen Datensatz zu Ihrer Person finden.',
                     'Wir konnten keine Daten zu Ihrer Person finden. Bitte senden Sie uns Ihre Anschrift.',
                     'Bitte teilen Sie uns Ihr Geburtsdatum mit. Ohne diese Angabe konnten wir keine Daten zu Ihrer Person finden.',
                     'Wir haben noch keine Daten zu Ihrer Person gefunden.',
                     'Wir haben keine Daten zu Ihrer Anfrage gefunden.',
                     'Wir haben Ihre Daten nicht außerhalb der EU gespeichert.',
                     'Wir haben keine Daten zu Ihrer Person außerhalb der EU gespeichert.',
                     'Wir haben keine Daten zu Ihrer Person in unserer Marketingdatenbank gefunden.',
                     'Wir haben keine Daten zu Ihrer Person länger als nötig gespeichert.',
                     'Wir haben Ihre Daten gespeichert.',
                     'Wir konnten keine Daten zu Ihrer Person finden, solange die Prüfung läuft.',
                     # Something is held, or the sentence is about something else than what they hold.
                     'Wir haben keine falschen Daten zu Ihrer Person gespeichert.',
                     'Wir haben keine weiteren Daten zu Ihrer Person gespeichert.',
                     'Zu Ihrer Person haben wir keine sensiblen Daten gespeichert.',
                     'Außer Ihrem Namen haben wir keine Daten zu Ihrer Person gespeichert.',
                     'Wir haben keine Daten zu Ihrer Person ohne Rechtsgrundlage gespeichert.',
                     'Es wurden keine Verstöße bei der Verarbeitung Ihrer Daten festgestellt.',
                     'Es wurden keine Gründe für eine Löschung der Daten zu Ihrer Person gefunden.',
                     # Still looking, or asking without "bitte".
                     'Wir haben keine Daten zu Ihrer Person gefunden. Die Prüfung ist noch nicht abgeschlossen.',
                     'Wir haben keine Daten zu Ihrer Person gefunden. Teilen Sie uns Ihre frühere Anschrift mit.',
                     'Wir haben keine Daten zu Ihrer Person gefunden. Können Sie uns Ihr Geburtsdatum nennen?'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        for text in ('wir haben keine ' * 3000, 'da ihre person ' * 3000, 'u. g. ' * 6000, 'wir haben ihre person keine daten ' * 2000):
            began = time.time()
            replies.classify(text)
            self.assertLess(time.time() - began, 20, text[:40])

    def test_a_turkish_reply_that_deleted_or_found_nothing_is_read(self):
        for text in ('Kişisel verileriniz sistemlerimizden silinmiştir.',
                     'Sayın Ayşe Yılmaz, talebiniz doğrultusunda tüm kişisel verileriniz sistemlerimizden kalıcı olarak silinmiştir. Bilgilerinizi rica ederiz.',
                     'Başvurunuz tarafımıza ulaşmıştır. Tarafınıza ait kişisel veriler 12.12.2026 tarihinde şirketimiz tarafından silinmiş ve yok edilmiştir. Saygılarımızla',
                     'Merhaba, verilerinizi veri tabanımızdan sildik.',
                     'İyi günler, kişisel verileriniz silinmiştir.',
                     'Sayın Hüseyin Korkmaz, kişisel verileriniz silinmiştir.'):
            self.assertEqual(replies.classify(text), 'done', text)
        for text in ('Tarafınıza ait herhangi bir kişisel veri bulunmamaktadır.',
                     'Başvurunuz üzerine yapılan inceleme sonucunda, şirketimiz nezdinde size ait herhangi bir kişisel veri bulunmadığı tespit edilmiştir. Bilgilerinize sunarız.',
                     'Kişisel verilerinize sistemlerimizde rastlanmamıştır.',
                     'Sistemlerimizde size ait bir kayıt bulunamadı.',
                     'Hakkınızda işlenen herhangi bir kişisel veri tespit edilememiştir.'):
            self.assertEqual(replies.classify(text), 'no_record', text)
        # Not deleted, not yet, only a part, something kept, a demand, a refusal, or a sentence about the letter settles nothing,
        # in capitals or without the Turkish letters too.
        for text in ('Kişisel verileriniz silinmemiştir.',
                     'Kişisel verileriniz 30 gün içinde silinecektir.',
                     'Kişisel verileriniz silinmiş midir?',
                     'Kişisel verilerinizin silinmesi mümkün değildir.',
                     'Kişisel verilerinizin bir kısmı silinmiştir.',
                     'Kişisel verileriniz silinmiştir. Fatura kayıtlarınız yasal süre boyunca tutulmaktadır.',
                     'Kişisel verileriniz silinmiştir. Fatura bilgileriniz sistemimizde bulunmaktadır.',
                     'Kişisel verileriniz silinmiştir. Yedekler altı ay içinde silinecektir.',
                     'Kişisel verileriniz silinmiştir. Finansal kayıtlarınızı silemiyoruz.',
                     'Kişisel verileriniz pazarlama listemizden silinmiştir.',
                     'Pazarlama verileriniz silinmiştir.',
                     'Kişisel verileriniz silinmiştir. Ancak fatura bilgileriniz yasal süre boyunca tutulacaktır.',
                     'Kişisel verileriniz sistemlerimizden silinmiştir. Fatura kayıtlarınız 10 yıl saklanacaktır.',
                     'Kimliğinizi doğrulamanız gerekmektedir. Kişisel verileriniz silinmiştir.',
                     'Talebiniz reddedilmiştir. Kişisel verileriniz silinemez.',
                     'Talebiniz reddedilmiştir. Tarafınıza ait herhangi bir kişisel veri bulunmamaktadır.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunamamıştır. Lütfen telefon numaranızı iletiniz.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunamamıştır. Telefon numaranızı paylaşır mısınız?',
                     'Tarafınıza ait herhangi bir kişisel veri bulunamamıştır. Kimlik fotokopinizi göndermenizi rica ederiz.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunamamıştır. İncelememiz devam etmektedir.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunamamıştır. İletmeniz gereken bilgi: telefon numaranız.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunamamıştır. İnceliyoruz.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunmamaktadır. Kimliğiniz doğrulanamamıştır.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunmamaktadır. Doğum tarihinizi yazınız.',
                     'Tarafınıza ait herhangi bir kişisel veri bulunmamaktadır. TELEFON NUMARANIZI İLETİNİZ.',
                     'Size ait veri bulunmuyor. Lutfen telefonunuzu gonderin.',
                     'Başvurunuz bulunamamıştır. Kaydınız bulunmamaktadır.',
                     'Henüz tarafınıza ait herhangi bir kişisel veri bulunamamıştır.',
                     'Size ait bir başvuru kaydı bulunmamaktadır.',
                     'Size ait hatalı veri bulunmamaktadır.',
                     'Pazarlama sistemimizde size ait kişisel veri bulunmamaktadır.',
                     'Sistemlerimizde kişisel verileriniz bulunmaktadır.',
                     'Herhangi bir kayıt bulunmamaktadır.'):
            self.assertNotIn(replies.classify(text), ('done', 'no_record'), text)
        for text in ('kişisel verileriniz ' * 3000, 'size ait veri bulunma ' * 3000, 'sayın veri ' * 5000, 'kayıt. ' * 8000, 'veri tamamla' * 3000, 'veri başvuru ' * 3000):
            began = time.time()
            replies.classify(text)
            self.assertLess(time.time() - began, 20, text[:40])

    def test_replies_from_issues_199_and_279_are_read(self):
        steps = 'We do not accept privacy requests received via email. Right to Opt-out: 1. Navigate to https://www.x.com/opt-out 2. Enter your name and email, and submit 3. Click the link that was sent to your email'
        for text, kind in {
            'As we have no Personal Information such as name, address, or phone number within our systems other than the Mobile Ad ID (MAID), without your original MAID we are unable to confirm if we have ever '
            'collected information from your device. Please resubmit your request with the Mobile Advertising ID of your device via the privacy request form on our website: https://www.x.com/privacy-request/': 'use_form',
            '[Request received] To remove your listing, we need the link to your profile page. A search results page is not enough. '
            "To process this request, please reply with the following for each person you represent: The X profile URL for that person's listing": 'wants_details',
            'Please reply to this email with your mobile device identifier.': 'wants_details',
            steps: 'use_form',
            steps + '. Please click the link below to confirm this request.': 'click_link',
            'Click the link that was sent to your email.': 'click_link',
            "We've received your request. The above stated information will be redacted from our website within 5 days. You can confirm that your information has been removed after 5 days.": 'received',
            'You can confirm that your information has been removed on our website.': 'done',
            'Your information has been placed on our permanent suppression list.': 'suppressed',
            'Your information will be placed on our permanent suppression list.': 'unclear',
            'Your Do Not Sell or Share Request at Example.ai was Resolved. Example.ai resolved your Do Not Sell or Share My Personal Information request.': 'suppressed',
            'Your right to erasure has been completed.': 'done',
            'We do not hold any of your data.': 'no_record',
            'There is no data stored.': 'no_record',
            'We were not able to find a profile that matched.': 'no_record',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('Your Do Not Sell request at Example.ai was resolved as denied.', 'Your Do Not Sell request at Example.ai was not resolved.', 'Once we have resolved your Do Not Sell request, we will write to you.',
                     'There is no data stored in cookies.', 'There is no data stored yet.', 'If there is no data stored, we will tell you.'):
            self.assertNotIn(replies.classify(text), ('done', 'suppressed', 'no_record'), text)
        for text in ('1. go to https://x ' * 3000, 'do not sell request at a.b ' * 3000, 'please submit your request ' * 3000, 'you can confirm that it ' * 3000):
            began = time.time()
            replies.classify(text)
            self.assertLess(time.time() - began, 20, text[:40])

    def test_a_pointer_to_the_privacy_notice_is_not_their_form(self):
        pointer = 'For additional information about our privacy practices and your privacy rights, please visit our privacy notice: https://x.com/privacy/'
        self.assertEqual(replies.classify('Based on the information you provided, we were unable to accurately locate a matching record in our databases. ' + pointer), 'no_record')
        self.assertNotEqual(replies.classify(pointer), 'use_form')
        self.assertNotEqual(replies.classify('We were unable to accurately locate a matching record yet.'), 'no_record')
        for text in ('For more information about how to submit a request, please visit our privacy policy.',
                     'For further information, please visit our privacy policy to opt out.',
                     'For more information, please visit our privacy notice: https://x.com/p to submit a request.',
                     'Please visit our privacy policy.',
                     pointer + '. To delete your data, please complete our web form.'):
            self.assertEqual(replies.classify(text), 'use_form', text)

    def test_data_not_subject_to_processing_is_no_refusal(self):
        # A Bulgarian DPO's reply: nothing is stored, so nothing is processed. "not subject to" here is about the data,
        # not about a law the company says it is outside of, and the reply must not draw the answer to a refusal.
        reply = ('Following a thorough verification across our systems and databases, we hereby formally confirm, in accordance with '
                 'Article 15(1) of the GDPR, that no personal data associated with the details you provided is currently stored, '
                 'processed, or used by the Company Media GVP Ltd.\nConsequently, your personal data is not subject to any processing '
                 'activities, direct marketing communications, or disclosure to third parties by our organization, and no further action '
                 'is required with respect to withdrawal of consent (Article 7), erasure (Article 17), notification to recipients '
                 '(Article 19), or objection to processing (Article 21).')
        self.assertEqual(replies.classify(reply), 'no_record')
        self.assertNotEqual(replies.classify('Consequently, your personal data is not subject to any processing activities.'), 'refused')
        for text in ('Our U.S. entities are not subject to the EU General Data Protection Regulation.',
                     'Moreover, we are not subject to the GDPR because we are not based in the EU.',
                     'Your request is not subject to the CCPA.'):
            self.assertEqual(replies.classify(text), 'refused', text)
        for text in ('No personal data associated with the details you provided is stored yet; we are still searching.',
                     'If no personal data associated with the details you provided is stored, we will tell you.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        # "Not subject to" about the company or the request, or with a law or a reason after it, still refuses.
        for text in ('Your request is not subject to further processing because you are not a California resident.',
                     'We are not subject to disclosure obligations under the CCPA.',
                     'Publicly available records are not subject to sale restrictions and will remain on our site.',
                     'Your data is not subject to disclosure under the Act.',
                     'Your personal data is not subject to any processing, but your request has been denied.'):
            self.assertEqual(replies.classify(text), 'refused', text)
        for text in ('Your data is not subject to any such processing.', 'Your personal data are not subject to automated processing or marketing.'):
            self.assertNotEqual(replies.classify(text), 'refused', text)
        # Something may still be held, or the search is still open: none of these closes the request.
        for text in ('No personal data associated with your name is stored longer than necessary.',
                     'No personal data relating to your e-mail address is stored outside the EU.',
                     'No personal data related to your information is held by third parties.',
                     'No data associated with your email address is stored in our marketing database, but we do hold your purchase history.',
                     'No personal data associated with the details you provided is processed without a legal basis.',
                     'We cannot confirm that no personal data associated with the details you provided is stored.',
                     'Please confirm your date of birth so we can verify that no personal data associated with your details is stored.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        self.assertEqual(replies.classify('No personal data associated with the details you provided is currently stored in our systems.'), 'no_record')

    def test_a_demand_that_waits_on_a_condition_of_yours_asks_for_nothing_now(self):
        # Real replies, trimmed. Each was read as a demand for details, so the reply that answers one would have gone to a
        # broker that holds nothing, has refused, or has pointed to its form.
        self.assertEqual(replies.classify(
            'With the exception of the personal data you provided to us in connection with your request, we do not hold any personal '
            'data relating to you. Should you nevertheless have reason to believe that we hold personal data relating to you, we would '
            'ask you to provide us with further details that will enable us to identify you and search our records.'), 'no_record')
        self.assertEqual(replies.classify(
            'GDPR does not apply to us. We are not required to remove your personal information. If you believe that this determination '
            'was made in error, please respond to this email with detailed information that supports your claim. If you have made a '
            'request to disclose information that we might have on you, we require additional information that will be used to verify '
            'your identity.'), 'refused')
        self.assertNotEqual(replies.classify(
            'To protect your information, we need to verify your identity before processing your request. You can verify your identity '
            'by filling out the form located at https://example.com/removal-form/. In some cases, we may require additional information '
            'to verify your identity.'), 'wants_details')
        # The condition is set aside, not what follows it, and naming the one detail they search on is still a demand.
        for text in ('If you believe we hold other information, please provide your postal address and postcode.',
                     'If you believe we hold your data, please send further details, and we need your phone number now.',
                     'We searched and found nothing. In some cases we may need more details, and we need your phone number now.',
                     'If you want us to delete your data, we need additional information.',
                     'We do not hold your data. If you believe we do, that is fine. We require additional information to search again.'):
            self.assertEqual(replies.classify(text), 'wants_details', text)
        # A reply with no full stops is read in time that does not run away.
        started = time.monotonic()
        replies.classify('should you have reason to believe ' + 'we hold data and ' * 3000)
        self.assertLess(time.monotonic() - started, 5)
        # Nor one that says the condition, or a giving word, thousands of times: "if you believe send" a thousand times took
        # two minutes when the look ahead tried every giving word in the sentence.
        for text in ('if you believe send ' * 5000, 'if you believe ' + 'send ' * 20000, 'if you believe ' * 6000):
            started = time.monotonic()
            replies.classify(text)
            self.assertLess(time.monotonic() - started, 5, text[:40])

    def test_refusals_nothing_held_and_suppression_lists_said_in_plain_words(self):
        # Wordings brokers use, reworded, with made-up names. A plain refusal read as unclear, or as a receipt after a
        # thank-you, so the answer and the final notice never came. A broker that holds nothing, or has put you on its
        # suppression list, read the same way, so the tool chased a broker that had already answered.
        thanks = 'Thank you for contacting us regarding your privacy request. '
        for text, kind in {
            'Your request has been refused.': 'refused',
            thanks + 'Your deletion request was refused because it did not meet our requirements.': 'refused',
            'We have refused your request.': 'refused',
            'We have declined your request.': 'refused',
            'We must respectfully decline your request.': 'refused',
            'Example Data declines your request.': 'refused',
            'Example Data declines to process requests sent by email.': 'refused',
            'This email is our formal refusal of your deletion request.': 'refused',
            'Your information is not in our system.': 'no_record',
            thanks + 'Your personal data is not held in our databases.': 'no_record',
            'There is no data stored in Example Data with the email address provided.': 'no_record',
            'The details you provided, such as your name and email address, do not correspond to any records in our system.': 'no_record',
            'It has been added to our suppression list.': 'suppressed',
            "We've added this email address to our suppression list.": 'suppressed',
            'We completed your request and added your details to our suppression list.': 'suppressed',
            'The email address is suppressed in our data broker datasets.': 'suppressed',
            'Your request has not been processed due to lack of accurate postal information.': 'wants_details',
            'We have hashed and deleted from our services the email address you gave.': 'done',
            'Please follow the appropriate link below to complete the opt-out or deletion process.': 'use_form',
            'We are asking you to use our designated methods for privacy requests.': 'use_form',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        # The same words that refuse nothing: a denial of refusing, a list of objections kept so they are respected, a
        # refusal to sell, a condition, and words of a letter quoted back. "Is still refused" and "this refusal" are the
        # tool's own final notice.
        for text in ('We have not declined or refused your erasure request. This is not a refusal to act; we have deleted your data.',
                     'We keep a list of processing refusals so that your objection is respected.',
                     'Our refusal to sell personal information is set out in our policy.',
                     'If your request is refused, you may appeal.',
                     'Your reply declines this request.',
                     'You have declined this request.',
                     'If the request is still refused after that date, I will file a complaint about this refusal.',
                     'We will decline requests that are incomplete.',
                     # A refusal word that is denied, or asked about in words quoted back, to the end of its sentence.
                     'No part of the request is declined.',
                     'Nothing in this request was declined.',
                     'No part of your request has been refused, and we have deleted your data.',
                     'None of your requests were rejected.',
                     'Please state the specific reason any part of the request is declined.',
                     'Tell me the reason it is declined.'):
            self.assertNotEqual(replies.classify(text), 'refused', text)
        # The denial stops at a comma or a new clause; a refusal after it still counts.
        for text in ('None of the exemptions apply, and your request has been declined.',
                     'None of the exemptions apply; your request is declined.',
                     'For the reasons above, your request has been declined.'):
            self.assertEqual(replies.classify(text), 'refused', text)
        for text in ('Your information is not in our system yet.',
                     'If your information is not in our system, we will tell you.',
                     'The details you provided do not match any records in our system, so we cannot verify you.',
                     'There is no data stored in our archive with the email address provided yet.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        for text in ('Your email address will be added to our suppression list.', 'If you are added to our suppression list, you will hear from us.'):
            self.assertNotEqual(replies.classify(text), 'suppressed', text)
        # A name before "declines" is any word, so a long reply is still read once.
        started = time.monotonic()
        replies.classify('acme-data ' * 20000 + 'declines')
        self.assertLess(time.monotonic() - started, timed_budget(5, 20))

    def test_more_replies_from_issue_199_read_as_done_details_or_a_pointer(self):
        # Completion stated beside a later offer, and a question link after it. The wording is the broker's; names are left out.
        for text in (
            'The information provided has been added to our suppression lists. If we held any additional data on this '
            'consumer it has been deleted . We have marked this request as completed . If you wish to provide additional '
            'contact information for removal, please submit via the following form',
            'We have taken action per your request. If there are any additional questions, please visit our Privacy Center',
            'We have marked this request as completed.',
            'This request has been marked as processed.',
        ):
            self.assertEqual(replies.classify(text), 'done', text)
        # A condition, a part or a future step is not done, and a demand beside it still wins.
        for text in ('We have taken action per your request to the extent we hold data about you.',
                     'We have marked this request as completed in part.',
                     'We will mark this request as completed once we verify your identity.'):
            self.assertNotEqual(replies.classify(text), 'done', text)
        self.assertEqual(replies.classify('We have marked this request as completed. Please provide a copy of your passport.'), 'wants_id')
        self.assertEqual(replies.classify('We have taken action per your request. Please provide your date of birth.'), 'wants_details')

        # "Marked as completed" closes a ticket. A refusal, a form or a demand anywhere in the reply still wins.
        for text, kind in {
            'We have taken action per your request. However, your request is denied.': 'refused',
            'We have marked your request as completed. We were unable to verify your identity.': 'refused',
            'We have marked your request as completed. You must complete our web form to finish.': 'use_form',
            'We have marked this request as completed. If you want your data deleted, please submit via the following form.': 'use_form',
            'We have taken action on your request. We are now reviewing your data.': 'unclear',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('We require a phone call to complete this.', 'We need a few days to address your request.', 'We need an additional 45 days to address your request.'):
            self.assertNotEqual(replies.classify(text), 'wants_details', text)

        # A question link is for questions, not a form for making a request.
        for text in ('We have received your request. If you have any questions, please visit our Privacy Center.',
                     'If there are any additional questions, please visit our Privacy Center'):
            self.assertNotEqual(replies.classify(text), 'use_form', text)
        self.assertEqual(replies.classify('We have received your request. If there are any additional questions, please visit our Privacy Center.'), 'received')
        for text in ('If you have any questions about how to submit a request, please visit our Privacy Center.',
                     'If you have questions, please visit our Privacy Center to submit a request.',
                     'If you have questions, please visit our Privacy Center to opt out of the sale of your data.',
                     'Please visit our Privacy Center to submit your request.'):
            self.assertEqual(replies.classify(text), 'use_form', text)

        # The one detail they need is for details, and "we require a full mailing address" asks for one too.
        for text in (
            "The one further detail we need is the street address you want excluded . We don't ask you to verify your identity",
            'We require a full mailing address.',
            'To process your request we require a full mailing address.',
            'Please provide your full mailing address.',
            'The only detail we still need is your postal address.',
        ):
            self.assertEqual(replies.classify(text), 'wants_details', text)

        # A denial limited to people outside a region does not say nothing is held about you. One about you still does.
        for text in ('We do not hold any personal information about you, and we do not transfer data outside the EU.',
                     'We do not hold any information about you inside or outside the US.',
                     'We do not have any records for you and we do not process data outside of the United States.'):
            self.assertEqual(replies.classify(text), 'no_record', text)
        for text in ('We do not hold any information on individuals outside the US.',
                     'We do not hold any information on individuals outside of the United States.',
                     'We do not maintain consumer data for anyone outside of the United States.'):
            self.assertNotEqual(replies.classify(text), 'no_record', text)
        for text, kind in {
            'We do not hold any information on individuals outside the US. Please submit your request through our online form.': 'use_form',
            'We do not hold any information on individuals outside the US. We require a full mailing address.': 'wants_details',
            'Please disregard my previous message. After further review, we do not maintain consumer data for anyone outside of the United States. Otherwise, we do not have any of your information on file.': 'no_record',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_replies_reported_on_issue_199_on_26_december(self):
        for text, kind in {
            "Also, to process request via email, we are required to verify the identity of the data subject. For identity verification please provide the following details in connection with data subject rights request: * Confirm data subject's geographical location, while data subject data was collected by Example Co (US, India, SA, Europe, Other please confirm the other country) * Describe the nature of data subject relationship with Example Co (employee, ex-employee, job applicant, contractor, customer or specify if others) * Confirm that the email ID you shared of data subject is registered email ID with Example Co.": 'wants_details',
            "Also, to process request via email, we are required to verify the identity of the data subject. For identity verification please provide the following details in connection with data subject rights request: * Confirm data subject's geographical location * Describe the nature of data subject relationship with Example Co (employee, customer or specify if others). If you are submitting on behalf of someone else, please provide a signed Letter of Authorization or Power of Attorney.": 'wants_details',
            'We received your request, but do not have these details in our system. The details will not be published, shared or sold': 'no_record',
            'I cannot locate a matching record.': 'no_record',
            'We have not been able to locate or verify any personally identifiable information associated with you in our records. As such, there is no data available for deletion. We will keep a log of this request to ensure your data remains deleted.': 'no_record',
            'Delete Request: We have searched our records and resolved this request.': 'done',
            'We have processed your request to opt out of the sale of your personal information, subject to any exceptions provided for in applicable law.': 'suppressed',
            'We received your request to delete. Because you did not use the confirmation link within 7 days, we could not complete the deletion. We have, however, stopped selling or sharing the personal information in our records that matches this email address.': 'suppressed',
            'Thank you for your request. Please click here https://forms.example/request to fill out a request form. These requests cannot be made through privacy@broker.example': 'use_form',
            "Confirmation: You've opted out of the sale/sharing of personal data at Example Co": 'suppressed',
            'Whether you write for yourself or on behalf of someone else, please send a copy of your passport.': 'wants_id',
            'If you are writing for yourself or on behalf of someone else, please send your passport.': 'wants_id',
            'If you are writing on behalf of someone else, send a power of attorney. Please also send a copy of your ID.': 'wants_id',
            'If you are writing on behalf of someone else, send a power of attorney, and we need your passport.': 'wants_id',
            'Please send a notarized power of attorney.': 'wants_id',
            'If you have opted out of the sale of data, that stays. Your request has been completed.': 'done',
            'Your personal data has been deleted from our records.': 'done',
            'Hi Avery, I cannot locate a matching record. Thanks, Sam': 'no_record',
            'Hi. Please click here <https://forms.example/request> to fill out a request form. We received your email. These requests cannot be made through privacy@broker.example': 'use_form',
            "Privacy Request Update. Confirmation: You've opted out of the sale/sharing of personal data at Example Co.": 'suppressed',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        # A search that lacks something, a question, a condition or a promise closes nothing.
        for text, never in (
            ('Without your address we cannot locate a matching record.', ('done', 'no_record', 'suppressed')),
            ('Hi, without your postal address, we cannot locate a matching record.', ('done', 'no_record', 'suppressed')),
            ('I cannot locate a matching record. Can you give another email address?', ('done', 'no_record', 'suppressed')),
            ('I cannot locate a matching record. Please reply with your previous address.', ('done', 'no_record', 'suppressed')),
            ('We cannot locate a matching record yet.', ('done', 'no_record', 'suppressed')),
            ('We cannot locate any record of your request.', ('done', 'no_record', 'suppressed')),
            ('You gave no address, so we cannot locate a matching record.', ('done', 'no_record', 'suppressed')),
            ('We cannot locate a matching record. Our team is still searching.', ('done', 'no_record', 'suppressed')),
            ('If we do not have your details in our system, nothing happens.', ('done', 'no_record', 'suppressed')),
            ('We do not have your information in our system long enough to matter.', ('done', 'no_record', 'suppressed')),
            ('We stopped selling personal information in 2023.', ('done', 'no_record', 'suppressed')),
            ('If you have opted out of the sale of your data, we will write to you.', ('done', 'no_record', 'suppressed')),
            ('We have received your request to opt out of the sale of your personal information.', ('done', 'no_record', 'suppressed')),
            ('Do Not Sell Request: We have searched our records and resolved this request.', ('done', 'suppressed')),
            ('We have searched our records and resolved this request. However, your request is denied.', ('done', 'no_record', 'suppressed')),
            ('We will process your request to opt out of the sale of your personal information within 15 days.', ('done', 'no_record', 'suppressed')),
            ('We have not stopped selling your personal information.', ('done', 'no_record', 'suppressed')),
            ('We received your request. If you are writing on behalf of someone else, please provide a power of attorney.', ('wants_id',)),
            ('We received your request. Requests cannot be made through a third party.', ('use_form',)),
            ('We received your request. Please click here https://forms.example/x to fill out our feedback form.', ('use_form',)),
        ):
            self.assertNotIn(replies.classify(text), never, text)

    def test_a_late_denial_never_reopens_a_deletion(self):
        """CB Insights sent "Privacy Request Denied" for a link nobody opened, and the deletion notice on its own (issue 199)."""
        request = self.sent_request()
        denied, deleted = 'Privacy Request Denied. Your request has been denied.', 'We deleted the personal data.'
        replies.read_reply(self.state, request['ref'], deleted)
        replies.read_reply(self.state, request['ref'], denied)
        self.assertEqual(request['state'], 'done')

    def test_replies_reported_on_issue_199_on_29_december(self):
        for text, kind in {
            'We have processed your request and confirmed that we do not hold any personal data associated with this individual.':
                'no_record',
            'We have processed your request and confirmed that we do not hold any personal data associated with this individual. '
            'We have added their details to our suppression list to prevent future data collection.': 'no_record',
            "Example Audiences' audience data contains no names, email addresses, or other contact details, and nothing in a "
            'request is matched against it. For that reason, Example Audiences has no means of verifying that any audience '
            'record relates to the individual(s) identified in your request and cannot give access to, delete, or correct '
            'their audience data.': 'no_record',
            'Zu Ihren übermittelten Daten haben wir keine Übereinstimmung gefunden. Eine Löschung ist daher nicht erforderlich.': 'no_record',
            'in vorbezeichneter Angelegenheit bestätigen wir den Eingang Ihres Anliegens.': 'received',
            'con le informazioni ricevute non riusciamo a individuare con sufficiente certezza i dati a cui si riferisce la richiesta. '
            'Può indicarci il recapito a cui è arrivata la comunicazione o, se disponibile, il riferimento della campagna?': 'wants_details',
            'Our records are organized by address, and we were not able to positively identify you from the information '
            'provided. To complete your request, please reply to this email with: Your full first and last name / Your '
            'street address, city, state and ZIP code / Any other addresses you have lived at in the past few years': 'wants_details',
            'Thank you for contacting us. Our records are organized by address, and we were not able to positively identify '
            'you from the information provided. To complete your request, please reply to this email with: Your full first '
            'and last name / Your street address, city, state and ZIP code / Any other addresses you have lived at in the past few years': 'wants_details',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('We do not hold any personal data associated with this individual for marketing purposes.',
                     'We do not hold any personal data associated with this individual, but we hold other records.',
                     'We have no means of verifying that any audience record relates to you without your address.',
                     'Wir haben noch keine Übereinstimmung mit Ihren Daten gefunden.',
                     'Zu Ihren übermittelten Daten haben wir keine Übereinstimmung gefunden. Bitte senden Sie uns Ihre Anschrift.',
                     'Wenn wir zu Ihren Daten keine Übereinstimmung gefunden haben, melden wir uns.',
                     'Wir bestätigen den Eingang Ihres Anliegens nicht.',
                     'Wir bestätigen nicht den Eingang Ihres Anliegens.',
                     'Wir können den Eingang Ihres Anliegens nicht bestätigen.',
                     'Può indicarci la sua politica sulla privacy?',
                     'We are unable to delete your data because it is public record. To appeal, please reply with your name and the reason.',
                     'If you disagree, please reply with your name and the reason for your appeal.',
                     'Please reply to this email with any questions.'):
            self.assertNotIn(replies.classify(text), ('no_record', 'received', 'wants_details'), text)

    def test_replies_reported_on_issue_199_on_30_december(self):
        provider = ('Because Example Analytics acts solely as a service provider with respect to this information, we are not able to act on your '
                    'request directly, and we have forwarded your request to the relevant organizations for their review.')
        finished = 'Your privacy-related request (Request ID: ABCD1234EF) has been completed. '
        view = 'To view your completed request in the privacy portal, click the following link'
        form = 'Please complete our privacy request form using the link below'
        for text, kind in {
            provider: 'refused',
            # Whatever else it says was processed, your request was not acted on.
            'Your request has been processed. ' + provider: 'refused',
            provider + ' Please send your request to privacy@example.com.': 'moved',
            provider + ' Please use our online form.': 'use_form',
            'We have deleted the personal data we hold ourselves. ' + provider: 'done',
            'Your personal data has been deleted from our own marketing database. ' + provider: 'done',
            'You have been opted out of the sale of your information. ' + provider: 'suppressed',
            # Said of other people's data, not of your request.
            'We have received your request and will respond within 45 days. Where we act only as a service provider, we are not able to act on your request.': 'received',
            'Your personal data has been deleted. Where we act solely as a processor for our clients, we cannot process your request.': 'done',
            'The records have been deleted. ' + provider: 'done',
            'We deleted your data. ' + provider: 'done',
            'Your data has never been deleted. Your request has been completed. ' + provider: 'refused',
            'We completed your deletion request.': 'done',
            'We completed your deletion request. We cannot act on information we hold only as a service provider for a business customer.': 'done',
            'We completed your deletion request. Please send a copy of your passport.': 'wants_id',
            'We completed your deletion request. Certain information is exempt.': 'refused',
            finished + view + '.': 'done',
            'Dear Avery, ' + finished[0].lower() + finished[1:] + view + ': https://example.com/request Thank you, Example Privacy Team': 'done',
            form + ' and provide your full street address. We need your full street address to find you.': 'use_form',
            'Please provide your postal address. Alternatively, ' + form[0].lower() + form[1:] + '.': 'wants_details',
            form + ' and attach a copy of your passport.': 'wants_id',
            form + '. Please provide your postal address so that we can find you.': 'wants_details',
            'We have no records about you in our database. If you wish to submit another request, ' + form[0].lower() + form[1:] + '.': 'no_record',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        self.assertEqual(replies.classify(finished + view + '.', [['done', 'your privacy-related request']]), 'done', 'a taught rule is no longer held back by the link')
        # What a notice says before or after may be the real outcome, and a link may ask for more: it stays a link to open.
        for more in (' to verify your email.', ' within 7 days to keep your request open.', '. Please click this link to confirm your identity.',
                     '. We could not confirm your identity, so no action was taken.', '. Resolution: Rejected.', '. The deletion will take up to 45 days.',
                     '. Then press "Confirm deletion" in the portal.', '. Thank you. Outcome: denied.', '. Thank you, Example. Deletion failed.'):
            self.assertEqual(replies.classify(finished + view + more), 'click_link', more)
        for before in ('We were unable to verify your identity. ', 'Status: Denied. ', 'Request type: Access. ', 'Your request was closed as we did not hear from you. '):
            self.assertEqual(replies.classify(before + finished + view + '.'), 'click_link', before)
        for start in ('Your identity verification request has been completed. ', 'Your access request has been completed. ', 'Your request has been denied. '):
            self.assertEqual(replies.classify(start + view + '.'), 'click_link', start)
        for text in ('We are not acting solely as a service provider here, so there is no reason we cannot act on your request.',
                     'Once we completed your deletion request, we will write.', 'We completed your deletion request in part.', 'We have not completed your deletion request.',
                     'You state that we completed your deletion request. We will look into it.', 'We completed your deletion request. The result: denied.',
                     'We completed your deletion request. The listing under your maiden name remains online.', 'We completed your deletion request. No data was deleted.',
                     'Our earlier email said we completed your deletion request. That was sent in error.',
                     'We completed your deletion request. We will delete your data within 45 days.', 'We completed your deletion request. Unfortunately we could not verify your identity.',
                     'We completed your deletion request. We cannot delete public records.'):
            self.assertNotIn(replies.classify(text), ('done', 'refused'), text)

    def test_replies_reported_on_issue_199_on_1_january(self):
        nothing_by_mail = 'Requests submitted by email will not be processed.'
        no_more = 'There are no additional actions we can take on our end.'
        may_ask = 'We may request additional information to verify your identity before processing your deletion request.'
        erased = "We've successfully completed the process of erasing all data linked to your email address"
        gone = 'Your data erasure from Example GTM is complete'
        for text, kind in {
            # The form, whatever details the reply also names.
            'Example only accepts privacy rights requests through the methods listed in the Example Privacy Notice. Please provide your full name and address. ' + nothing_by_mail: 'use_form',
            'Please provide your current residential address through the applicable designated privacy request form below.': 'use_form',
            'Please submit your request directly through our Privacy Portal. Please note that to protect your personal data, ' + may_ask[0].lower() + may_ask[1:]: 'use_form',
            'The fastest and simplest way to make your request is to use our easy, self-service tool. If you have further questions, please respond with confirmation that you are the person listed.': 'use_form',
            'Please reply with your date of birth. Please provide your current address through the request form below.': 'wants_details',
            'Please send a copy of your passport. ' + nothing_by_mail: 'wants_id',
            'We hold no data about you. ' + nothing_by_mail: 'no_record',
            'Your data has been deleted. ' + nothing_by_mail: 'done',
            # What may be asked later is not asked now.
            'We received your request. ' + may_ask: 'received',
            'We received your request. ' + may_ask[:-1] + ', and we need your phone number now.': 'wants_details',
            'Please provide your address. ' + may_ask: 'wants_details',
            'To continue, please reply with the complete U.S. mailing address you would like us to act on.': 'wants_details',
            'We will gladly submit a privacy request via our online privacy portal on your behalf. Because our database is based on tax records we will need the following information to ensure proper matching.': 'wants_details',
            # A confirmation with a deadline is no receipt.
            'We received your request. We need you to confirm that you control the email address on the request before we act on it. Please confirm within 7 days.': 'click_link',
            # Said as done, of all of it.
            erased + '.': 'done', gone: 'done', 'Confirmation: ' + gone + '.': 'done', 'Confirmation: ' + gone + ' Confirmation: ' + gone: 'done',
            'We have completed the review and deleted your personal data.': 'done',
            'We have completed the deletion of your account data.': 'done',
            'We have completed your request.': 'done',
            'We have completed our search and found no records.': 'no_record',
            # Off the site or on the list, and nothing about what they hold.
            'We have located and removed any Example listings that correspond to the information you provided with your opt-out request.': 'suppressed',
            "We've completed our suppression process. More information and self-help tools can be found on our Privacy Center.": 'suppressed',
            'You have been opted out of the sale of your information. ' + no_more: 'suppressed',
            'We have deleted your data. ' + no_more: 'done',
            'We have reviewed your case and can confirm that all available steps and guidance were provided. At this time, ' + no_more[0].lower() + no_more[1:]: 'refused',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)
        for text in ('Once ' + erased[0].lower() + erased[1:] + ', we will write.', erased + ' from our newsletter list.', 'Once ' + gone[0].lower() + gone[1:] + ' you will hear from us.',
                     gone.replace(' is ', ' is not ') + '.', gone + ' in part.', gone + '. Some records remain.', gone.replace('Example GTM', 'our mailing list') + '.',
                     'We cannot confirm that ' + gone[0].lower() + gone[1:] + '.', 'We have completed our review of your deletion request.', "We've completed the verification. We will be in touch.",
                     "We've completed the process of reviewing all data linked to your email address.", "Once we've completed our suppression process, the listing disappears.",
                     "We've completed our suppression process review. Nothing was changed.", 'We have not located and removed any listings that correspond to your details.'):
            self.assertNotIn(replies.classify(text), ('done', 'no_record', 'suppressed'), text)

    def test_a_finished_notice_with_its_title_and_footer_from_issue_199(self):
        notice = ('{}Your privacy-related request (Request ID: ABCD1234EF) has been completed. To view your completed request in the privacy portal, click the following link. '
                  'Open request {}This email was sent from {}')
        title = '(Request ID: ABCD1234EF) Your Privacy Request has been completed '
        questions = 'If you have any questions, please contact a member of the privacy team. '
        for start, middle, end in ((title + 'Example GmbH Dear Avery Exampleton, ', questions, 'Example GmbH'), (title + title, questions, 'Example GmbH.'), ('', questions, 'Example'), (title, '', 'Example & Sons Ltd')):
            self.assertEqual(replies.classify(notice.format(start, middle, end)), 'done', (start, middle, end))
        for start, middle, end in ((title + 'Other Ltd Dear Avery, ', '', 'Example GmbH'), (title + 'Request denied Dear Avery, ', '', 'Example GmbH'), ('', 'Status: Denied. ', 'Example GmbH'),
                                   ('', 'We could not confirm your identity. ', 'Example GmbH'), ('', '', 'Example GmbH Outcome denied'), ('', '', 'Example GmbH. Your request was rejected.')):
            self.assertEqual(replies.classify(notice.format(start, middle, end)), 'click_link', (start, middle, end))

    def test_replies_close_to_the_ones_of_1_january_keep_their_reading(self):
        """Found by trying to break the rules above: each of these closed a request, lost a demand or refused nothing."""
        gone = 'Your data deletion from Example is complete'
        finished = 'Your privacy-related request (Request ID: ABCD1234EF) has been completed. To view your completed request in the privacy portal, click the following link. Open request This email was sent from Example'
        no_more = 'There are no further actions we can take on our end.'
        for text, kind in {
            # Still to come, or only on a condition.
            'We have received your request. It can take up to 45 days before your data deletion is complete.': 'received',
            'We have received your request. An email will follow confirming that your data deletion is complete.': 'received',
            'Thank you for your request. We are working to make sure your data deletion is complete.': 'received',
            gone + ' once verified.': 'unclear', gone + ' after 30 days.': 'unclear', gone + ' when our suppliers confirm.': 'unclear',
            gone + '. ' + 'Thank you for your patience with this. ' * 16 + 'Your request was denied.': 'refused',
            'Your data deletion from public search results is complete.': 'unclear', 'Your data deletion from partner sites is complete.': 'unclear',
            'We have received your request. What happens next: 1. We verify your identity. 2. We search our systems. 3. Your data deletion is complete.': 'received',
            gone + '. We maintain a copy of transaction records for 7 years.': 'unclear', gone + '. Some records are held for legal reasons.': 'unclear',
            'Your data deletion from most systems is complete.': 'unclear',
            # A second sentence behind the sender's name.
            '(Request ID: ABCD1234EF) Your Privacy Request has been completed Dear Avery, Request partially fulfilled ' + finished: 'click_link',
            finished + '. Some records retained.': 'click_link', finished + '. Identity unverified.': 'click_link', finished + ' Identity unverified': 'click_link',
            finished + '. Action required.': 'click_link', finished + '.': 'done', finished + ' Data Services, Inc.': 'done',
            # A review, and then the deletion.
            'We have received your request. We have completed our review of your request, and your personal information has been deleted.': 'done',
            'We have completed our review of your request, and your personal information has been deleted. Public records are exempt from deletion.': 'done',
            'We have completed our review, and your data will be deleted within 30 days.': 'received',
            'We have completed our verification and your deletion request has been completed. Public records are exempt from deletion.': 'done',
            # Nothing more to do, after it was done or passed on.
            'We can confirm that all available steps have been taken to erase your data from our systems. ' + no_more: 'unclear',
            'Your data has been anonymized. ' + no_more: 'unclear', 'There is no further action we can take until you confirm your identity.': 'unclear',
            'We passed your request to our data supplier, who will delete your data. ' + no_more: 'received',
            'All available steps were provided. There are no further actions we can take until you confirm your identity.': 'unclear',
            # The demand behind "we may ask".
            'We have received your request. We may require additional information to verify your identity before processing your request: please provide your date of birth within 14 days.': 'wants_details',
            'We have received your request. We may require additional information to verify your identity before processing your request, so please reply with your date of birth.': 'wants_details',
            'We have received your request. We may require additional information to verify your identity before processing your request. Please provide it within 14 days.': 'wants_details',
            'Example only accepts requests through the methods described in our privacy policy, such as this mailbox. To continue, please reply with your full name and date of birth within 10 days.': 'wants_details',
            # A format, not a form, and some requests, not all.
            'Please provide your date of birth in the form MM/DD/YYYY within 10 days or your request will be closed.': 'wants_details',
            'Please provide your address in the form of a recent utility bill.': 'wants_details',
            'Please reply with your full name, address and date of birth within 10 days. Unsigned requests received by email cannot be processed.': 'wants_details',
            # A refusal stays one, with an appeal or a form beside it.
            'Your request has been denied. Requests submitted by email will not be processed.': 'refused',
            'We have denied your request. Requests submitted by email will not be processed.': 'refused',
            'Your request has been denied. To appeal this decision, we will need the following information to review it: your case number and your reasons.': 'refused',
            'Your request has been denied. To file an appeal you must verify that you own the email address.': 'refused',
            'We received your request. Next time, the quickest way to submit a deletion request is to visit our website.': 'received',
        }.items():
            self.assertEqual(replies.classify(text), kind, text)

    def test_a_refusal_nobody_wrote_after_your_answer_is_no_second_refusal(self):
        """Issue 199: a canned refusal came back within a minute of the answer to the first one, and set off the final notice."""
        refusal, passport = 'We cannot process your request.', 'Please send a copy of your passport.'
        self.person('california')
        # The second line: your newest answer counts, also when the canned mail repeats the older demand.
        cases = ((refusal, False, 40, False), (passport, False, 20, False), (refusal, False, -3600, False), (passport, True, 3 * 86400, False),
                 (refusal, False, 3 * 86400, True), (refusal, False, 0, True))
        made = tracker.prepare(self.state, len(cases))
        tracker.mark_sent(self.state, [request['ref'] for request in made])
        for request, (words, automatic, seconds, second) in zip(made, cases):
            with self.subTest(words=words, automatic=automatic, seconds=seconds):
                for demand, kind in ((passport, 'wants_id'), (refusal, 'refused')):
                    self.assertEqual(replies.read_reply(self.state, request['ref'], demand)['answer']['kind'], kind)
                    records.clear_mail(self.state, lambda item: item['ref'] == request['ref'])
                request['answered_at'] = went = clock.now()
                records.queue(self.state, self.state['profile'], self.state['brokers'][request['broker']], request['ref'], 'reminder', 'A reminder', 'Please answer.')
                again = replies.read_reply(self.state, request['ref'], words, automatic=automatic, arrived=went + seconds if seconds else 0)
                self.assertEqual('final_notice' in request['answers'], second)
                self.assertEqual((request['state'], bool(again['answer'])), ('refused', True) if second else ('answered', False))
                self.assertEqual([m['label'] for m in self.state['mail'] if m['ref'] == request['ref']], ['final-notice' if second else 'reminder'])

    def test_an_automatic_reply_that_asks_something_new_is_still_read(self):
        # Only a demand you answered before is a repeat. A new one, and a form of theirs, need you whoever sent them.
        request = self.sent_request('california')
        replies.read_reply(self.state, request['ref'], 'We cannot process your request.')
        records.clear_mail(self.state, lambda item: item['ref'] == request['ref'])
        request['answered_at'] = clock.now()
        self.assertEqual(replies.read_reply(self.state, request['ref'], 'Please send a copy of your passport.', automatic=True)['answer']['kind'], 'wants_id')
        records.clear_mail(self.state, lambda item: item['ref'] == request['ref'])
        request['answers'].append('use_form')
        self.state['brokers'][request['broker']]['rights_url'] = 'https://broker.example/privacy-request-form'
        replies.read_reply(self.state, request['ref'], 'Please use our online form.', automatic=True)
        self.assertEqual(request['state'], 'form')

    def test_a_reply_that_goes_on_after_nothing_matched_stays_open(self):
        nothing = 'Zu Ihren Daten haben wir keine Übereinstimmung gefunden. '
        for more in ('Bitte senden Sie uns eine Kopie Ihres Reisepasses.', 'Bitte teilen Sie uns Ihre früheren Wohnorte mit.', 'Wir benötigen Ihren vollständigen Namen.', 'Haben Sie früher unter einem anderen Namen gewohnt?',
                     'Eine Löschung lehnen wir ab.', 'Ihre E-Mail-Adresse ist in unserer Marketingdatenbank gespeichert.', 'Lediglich Ihre Telefonnummer liegt uns vor.', 'Die manuelle Prüfung dauert bis zu 30 Tage.',
                     'Ihre Daten werden an unsere Partner übermittelt.', 'Please send us your previous addresses.', 'Mit freundlichen Grüßen, Example GmbH. Ihre Anschrift bleibt gespeichert.'):
            self.assertEqual(replies.classify(nothing + more), 'unclear', more)
        self.assertEqual(replies.classify('We cannot process your request. ' + nothing), 'refused')
        self.assertEqual(replies.classify(nothing + 'Please use our online form to submit your request.'), 'use_form')
        for text in ('Bei der Prüfung Ihrer Identität haben wir mit den vorliegenden Daten keine Übereinstimmung festgestellt.', 'Zu Ihren Daten haben wir in der Robinsonliste keine Übereinstimmung gefunden.',
                     'Haben wir zu Ihren Daten keine Übereinstimmung gefunden?', 'Ihre Anschrift haben wir gelöscht. Zu Ihren Daten haben wir keine Übereinstimmung gefunden.',
                     'Wir haben keine Daten zu Ihrer Person gefunden. Bitte teilen Sie uns Ihre früheren Wohnorte mit.'):
            self.assertEqual(replies.classify(text), 'unclear', text)
        self.assertEqual(replies.classify('Guten Tag Avery Exampleton, vielen Dank für Ihre Anfrage. ' + nothing + 'Mit freundlichen Grüßen, Ihr Serviceteam'), 'no_record')

    def test_german_answers_are_read_only_when_every_sentence_is_known(self):
        nothing, end = 'Zu Ihren übermittelten Daten haben wir keine Übereinstimmung gefunden.', ' Mit freundlichen Grüßen'
        receipt = 'Hiermit bestätigen wir den Eingang Ihres Antrags.'
        more = ('Ihre Anfrage wird derzeit geprüft.', 'Ihr Anliegen wird manuell überprüft.', 'Unsere Archive werden derzeit durchsucht.', 'Wir suchen in unseren Archiven.', 'Für eine genaue Suche ist Ihr Geburtsdatum erforderlich.',
                'Schreiben Sie uns Ihre frühere Anschrift.', 'Antworten Sie auf diese E-Mail mit Ihrem Geburtsdatum.', 'Für Ihr Anliegen gibt es unser Kontaktformular.', 'Eine Passkopie ist Pflicht.', 'Ihre Anschrift bleibt in unserem Bestand.',
                'Ihre E-Mail-Adresse ist in unserem Verteiler enthalten.', 'Für Ihre E-Mail-Adresse gab es einen Treffer.', 'Die Datenlöschung erfolgt in 30 Tagen.', 'Füllen Sie das beigefügte Antragsformular aus.', 'Ihr Antrag ist unzulässig.')
        for text in more:
            for said in (text + ' ' + nothing + end, nothing + ' ' + text + end, nothing + end + ' Max Muster. ' + text, nothing + end + ' PS: ' + text, receipt + ' ' + text, text + ' ' + receipt, receipt + end + ' ' + text):
                self.assertEqual(replies.classify(said), 'unclear', said)
        start, name = 'Sehr geehrter Herr Dr. Exampleton, vielen Dank für Ihre E-Mail vom 27. Dezember 2026. ', ' Avery Muster, Example GmbH, Musterstr. 1, 12345 Berlin, Geschäftsführer: Max Muster, Amtsgericht Berlin HRB 1234'
        self.assertEqual(replies.classify(start + nothing + ' Eine Löschung ist daher nicht erforderlich. Bei Rückfragen stehen wir Ihnen gerne zur Verfügung.' + end + name), 'no_record')
        self.assertEqual(replies.classify(start + receipt + ' Wir melden uns innerhalb eines Monats bei Ihnen.' + end + name), 'received')

    def test_a_reply_that_asks_for_a_name_only_for_questions_asks_for_nothing(self):
        for text, kind in (('Your request has been denied because we do not serve your state. To appeal this decision, please reply to this email with your name and case number.', 'refused'),
                           ('We cannot process your request because the exemption applies. If you have questions about this decision, please reply to this email with your name and case number.', 'refused'),
                           ('We have completed your deletion request. If you have questions, please reply to this email with your name and case number.', 'done'),
                           ('We did not find any information about you in our systems. If you have any questions, please reply to this email with your name and postal address.', 'no_record'),
                           ('Your request has been denied because the data is public. Please reply with your name if you disagree.', 'refused'),
                           ('Your request has been honored. Please reply with your name if you would like written confirmation.', 'done'),
                           ('We will write to you when we do not hold any personal data relating to the data subject.', 'unclear'),
                           ('La sua richiesta è stata rifiutata. Potete indicarci il vostro indirizzo?', 'unclear'), ('I suoi dati sono stati cancellati. Può indicarci il riferimento della sua pratica?', 'unclear'),
                           ('Non abbiamo dati a suo nome. Può indicarci il recapito utilizzato?', 'unclear'), ('Your request has been denied. Può indicarci il riferimento?', 'refused'),
                           ('To verify your request, please reply to this email with your date of birth.', 'wants_details')):
            self.assertEqual(replies.classify(text), kind, text)

    def test_what_your_request_left_out_does_not_undo_nothing_held(self):
        for text in ('We do not have any records about you. Your request did not include a street address, so we were unable to verify your identity.',
                     'We do not hold any personal data relating to you. Your request did not include a phone number, so we searched by name and email.',
                     'Your request has been completed. We hold no personal information about you. Your message did not contain a phone number.',
                     'Bitte beachten Sie, dass eine Suche unter Ihrem Namen erfolgte. Es wurden keine Daten zu Ihrer Person gefunden.'):
            self.assertEqual(replies.classify(text), 'no_record', text)

    def test_audience_data_without_names_settles_nothing_beside_anything_they_do_hold(self):
        audience = "Example's audience data contains no names, email addresses, or other contact details. It has no means of verifying that any audience record relates to you."
        self.assertEqual(replies.classify(audience), 'no_record')
        for more, kind in ((' Our marketing database, however, holds your name and email address, and we decline to delete it.', 'refused'), (' You can opt out by using the form at https://example.com/optout.', 'use_form'),
                           (' Separately, our people search product holds your home address.', 'unclear'), (' We store cookie IDs that may be yours.', 'unclear'), (' Kindly confirm your address.', 'unclear'), (' However, we know your postal address.', 'unclear'), (' Our identity graph contains your name and home address.', 'unclear'),
                           (' Our records include your phone number.', 'unclear'), (' Your contact details are in the database of our affiliate, Example People.', 'unclear'), (' If you give us a device identifier we can search again.', 'unclear'),
                           (' A specialist will review your request within 45 days.', 'received'), (' Regards, Example Audiences. Our partner has your address.', 'unclear'), (' If we can identify you, please contact us.', 'unclear'), (' Kind regards, Privacy Team, Example Audiences LLC', 'no_record')):
            self.assertEqual(replies.classify(audience + more), kind, more)

    def test_words_that_rule_out_a_receipt_never_let_the_reply_close_the_request(self):
        states = ' We honor privacy requests received from residents of these states: California, Texas and Oregon. '
        for text in ('We received your request and it is under review.' + states + 'We have not found any records in a first search, and a specialist will review your request within 45 days.',
                     'Thank you for your request. Request types we processed this month include access and deletion. We will respond to yours within 45 days.' + states):
            self.assertEqual(replies.classify(text), 'unclear', text)

    def test_your_own_letter_lacking_something_is_not_nothing_held(self):
        for text in ('Your email does not have any information relating to the data subject. Please resend it with a name and address.', 'We received your letter. Your deletion request does not have any information relating to the data subject.',
                     'The email you sent does not have any information relating to the data subject.', 'The attached form does not have any information relating to the data subject.'):
            self.assertNotIn(replies.classify(text), ('no_record', 'done', 'refused'), text)
        self.assertEqual(replies.classify('We cannot process your request. Your message does not have any information concerning the individual.'), 'refused')
        self.assertEqual(replies.classify('We have processed your request and confirmed that we do not hold any personal data concerning the individual.'), 'no_record')

    def test_long_replies_with_the_new_words_are_read_in_time(self):
        for text in ('keine übereinstimmung x. ' + 'a. ' * 30000, 'zu ihren daten keine übereinstimmung x. ' * 2400, 'zu ihren daten haben wir keine übereinstimmung gefunden. ' * 1700):
            started = time.monotonic()
            replies.classify(text)
            self.assertLess(time.monotonic() - started, timed_budget(5, 20), text[:60])

    def test_a_receipt_or_no_match_does_not_hide_what_else_the_reply_says(self):
        receipt = 'Hiermit bestätigen wir den Eingang Ihres Antrags. '
        for more in ('Bitte senden Sie uns eine Kopie Ihres Ausweises.', 'Bitte teilen Sie uns Ihre Anschrift mit.', 'Um Ihre Identität zu prüfen, benötigen wir einen Nachweis.',
                     'Bitte klicken Sie auf den folgenden Link.', 'Bitte nutzen Sie unser Formular.', 'Eine Löschung lehnen wir ab.', 'Ihre Daten wurden gelöscht.',
                     'Ihre Daten sind bei uns nicht gespeichert.', 'Können Sie uns Ihr Geburtsdatum nennen?', 'Wir verweigern die Auskunft.', 'Ihre Daten bleiben gespeichert.',
                     'Teilen Sie uns Ihre Telefonnummer mit.', 'Ihre E-Mail-Adresse haben wir entfernt.'):
            self.assertEqual(replies.classify(receipt + more), 'unclear', more)
        for more in ('', 'Wir melden uns innerhalb eines Monats bei Ihnen.', 'Bitte haben Sie etwas Geduld.'):
            self.assertEqual(replies.classify(receipt + more), 'received', more)
        nothing = 'Zu Ihren Daten haben wir keine Übereinstimmung gefunden. '
        for more in ('Ihre Anfrage wird weiter bearbeitet.', 'Wir suchen weiter und melden uns.', 'Ihr Antrag ist noch in Bearbeitung.'):
            self.assertEqual(replies.classify(nothing + more), 'unclear', more)
        self.assertEqual(replies.classify(nothing + 'Falls Sie noch Fragen haben, melden Sie sich gern.'), 'no_record')
        for text in ('Zu Ihren Daten haben wir bisher keine Übereinstimmung gefunden.',
                     'Abbiamo cancellato i suoi dati. Se desidera, può indicarci un altro indirizzo e-mail.', 'Potete indicarci se avete ricevuto la nostra e-mail?',
                     'Our audience data contains no names, email addresses, or other contact details. Please send us your cookie ID so we can look it up.',
                     'We hold audience data, but we have no means of verifying that any record relates to you.',
                     'At this time, Example Maps is subject to state omnibus privacy statutes in Connecticut, Nebraska, and Texas. As described in our Privacy Policy, '
                     'we honor verified requests to exercise privacy rights received from residents of these states.'):
            self.assertEqual(replies.classify(text), 'unclear', text)

    def test_a_later_answer_about_what_was_deleted_is_no_deletion(self):
        first = ('Thank you for your request. As a first step, we have added the email details you gave us to our suppression list, which blocks them from use in our marketing. '
                 'The rest of your request will take longer. ')
        longer = 'Because of that complexity, we are extending the time for our full response by up to two months. '
        tells = 'That letter will tell you whether we held any data about you, what we deleted, and our answer to the other points in your request.'
        for text in (first + longer + tells, first + tells, first + longer):
            self.assertEqual(replies.classify(text), 'suppressed', text)
        for text in ('Our full answer will set out what we deleted.', 'We will inform you which records we have deleted.', 'Our next letter will explain how we deleted your data.',
                     'We have deleted your data from our main system. We are extending the deadline for the remaining systems by two months.',
                     'We found no records matching your email address. We need to extend the response period by two months to search our backups.'):
            self.assertNotIn(replies.classify(text), ('done', 'no_record'), text)
        for text in ('We have deleted your data. This email will tell you nothing else.', 'We have deleted your data and will inform you of any change.',
                     'We extended the deadline in May. We have now deleted your data.'):
            self.assertEqual(replies.classify(text), 'done', text)

    def test_no_data_relating_to_you_is_on_record(self):
        start = 'In response to your request, received at our address bajas@example.com / dpo@example.com, we inform you that, after checking our systems against the details provided, '
        end = (' The information provided in your communication will be retained solely to demonstrate that your request has been duly dealt with. '
               'The data will be retained for as long as necessary to deal with any claims. You may contact our Data Protection Officer or request further information on data protection by writing to dpo@example.com.')
        for text in ('no personal data relating to you is on record.', 'no personal data about you is currently stored in our systems.', 'no records concerning you were found.',
                     'no information on you has been found in our databases.', 'no personal data relating to you is held by us.'):
            self.assertEqual(replies.classify(start + text + end), 'no_record', text)
        for text in ('If no personal data relating to you is on record, we will close your request.', 'We cannot confirm that no personal data relating to you is on record.',
                     'So far, no personal data relating to you was found.', 'We will tell you once no personal data relating to you is on record.',
                     'No personal data relating to you is held longer than necessary.', 'No personal data relating to you is held in our marketing database.',
                     'No personal data relating to you is on record other than your email address.', 'No personal data relating to you is stored outside the EU.',
                     'An initial search shows that no personal data relating to you is on record.', 'You asked us to confirm that no personal data relating to you is on record.',
                     'No personal data relating to you was found. We are still searching our archives.', 'No records of your request were found.',
                     'Is it true that no personal data relating to you is on record?'):
            self.assertNotIn(replies.classify(text), ('no_record', 'done'), text)
        self.assertEqual(replies.classify('No personal data relating to you is on record. Please send us a copy of your ID so we can search again.'), 'wants_id')

    def test_the_rules_for_later_answers_and_nothing_on_record_read_long_replies_in_time(self):
        for text in ('no personal data relating to you is ' * 3000, 'a. ' * 30000, 'we are extending the time ' * 4000, 'will tell you ' * 7000, 'no data about you is held ' * 4000):
            started = time.monotonic()
            replies.classify(text)
            self.assertLess(time.monotonic() - started, timed_budget(5, 20), text[:60])
        for text in ('a.b' * 30000, 'a. ' * 30000, 'no data about you is held ' * 4000, 'we are extending the ' * 4000):
            started = time.monotonic()
            for rule in (replies.NONE_ON_RECORD, replies.EXTENDED, replies.WILL_TELL):
                re.sub(rule, ' ', text)
            self.assertLess(time.monotonic() - started, timed_budget(2, 8), text[:60])
