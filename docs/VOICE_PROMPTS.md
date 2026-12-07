# Call prompts (recorded once by scripts/generate_prompts.py)

Review the wording here; edit backend/i18n/voice/{hi,en}.json and run the script again. Lines with
values (amounts, case numbers, read-backs) are not listed: call control speaks them live.

| Key | Hindi | English |
|---|---|---|
| `voice_advice` | अगर अभी पैसे गए हैं, तो इस कॉल के बाद तुरंत 1930 पर कॉल करें और बैंक से खाता ब्लॉक कराएँ। OTP या PIN कभी न बताएँ। | If money was taken just now, call 1930 as soon as this call ends, and ask your bank to block the account. Never share your OTP or PIN. |
| `voice_anything_else` | क्या मैं आपकी और कोई मदद कर सकता हूँ? | Is there anything else I can help you with? |
| `voice_anything_else_v2` | क्या और कुछ है जिसमें मैं मदद करूँ? | Can I help you with anything else? |
| `voice_anything_else_v3` | और कोई बात हो तो बताइए। | Is there something else you need? |
| `voice_brief_new` | नए कॉलर, अभी कुछ दर्ज नहीं। | A new caller, nothing reported yet. |
| `voice_bye` | धन्यवाद। नमस्ते। | Thank you. Goodbye. |
| `voice_callback_missed` | नमस्ते, रक्षक गार्डियन का स्वचालित सहायक वापस कॉल कर रहा है। आपने अभी हमें कॉल किया था। | Hello, this is the automated assistant of Rakshak Guardian calling back. You called us a moment ago. |
| `voice_callback_verdict` | नमस्ते, रक्षक गार्डियन का स्वचालित सहायक आपके फ़ॉरवर्ड किए संदेश का नतीजा बता रहा है। | Hello, this is the automated assistant of Rakshak Guardian with the result for the message you forwarded. |
| `voice_cant_answer` | माफ़ कीजिए, इसका जवाब नहीं दे सकता। मैं संदेश जाँच सकता हूँ, शिकायत लिख सकता हूँ, या केस की स्थिति बता सकता हूँ। बाकी के लिए 1930 पर कॉल करें। | Sorry, I can't answer that one. I can check a message, take your complaint, or tell you your case status. For anything else, call 1930. |
| `voice_clarify` | माफ़ कीजिए, समझ नहीं आया। क्या आपके खाते से पैसे गए हैं, या कोई संदेश जाँचना है? | Sorry, I didn't follow. Has money been taken from your account, or do you want me to check a message? |
| `voice_clarify_v2` | थोड़ा और बताइए। क्या आपके खाते से पैसे कटे हैं, या कोई संदेश जाँचना है? | Sorry, could you tell me a little more? Has money gone from your account, or do you want a message checked? |
| `voice_consent_ask` | घबराइए नहीं, हम मदद करेंगे। क्या आपकी शिकायत लिखकर जाँचकर्ता को भेज दूँ? हाँ या ना बोलिए। | Don't worry, we will help. Shall I write down your complaint for a responder? Please say yes or no. |
| `voice_consent_declined` | ठीक है, कुछ भी सेव नहीं किया गया। पैसे गए हों तो अभी 1930 पर कॉल करें। नमस्ते। | Okay, nothing has been saved. If money was taken, call 1930 now. Goodbye. |
| `voice_danger` | दूसरे कॉलर का फ़ोन अभी काट दीजिए। कोई OTP, PIN या स्क्रीन न दिखाएँ। तुरंत 1930 पर कॉल करें। | Please hang up on the other caller now. Do not share any OTP, PIN or your screen. Call 1930 immediately. |
| `voice_faq_block` | अपने कार्ड या बैंक ऐप पर लिखे कस्टमर केयर नंबर पर कॉल करके कार्ड और UPI ब्लॉक कराइए। उस कॉल पर भी OTP या PIN कभी न बताएँ। | Call the customer care number printed on your card or in your bank's app, and ask them to block your card or UPI. Never share your OTP or PIN on that call. |
| `voice_faq_cost` | यह सेवा पूरी तरह मुफ़्त है। पैसे वापस दिलाने के नाम पर पैसे माँगने वाला धोखेबाज़ है। | This service is completely free. Anyone who asks you to pay to get your money back is a scammer. |
| `voice_faq_data` | OTP, PIN और कार्ड नंबर सेव होने से पहले छिपा दिए जाते हैं। आपकी जानकारी सिर्फ़ आपके केस का जाँचकर्ता देखता है, और वह भी आपकी हाँ के बाद। | Your OTP, PIN and card numbers are hidden before anything is saved. Your details go only to the responder handling your case, and only if you agree. |
| `voice_faq_money_back` | पैसे वापस आने का वादा नहीं कर सकता। पर जल्दी रिपोर्ट करने से बैंक के पास पैसे रोकने का सबसे अच्छा मौका होता है, इसलिए समय मत गँवाइए। | I can't promise the money will come back. But reporting quickly gives the bank the best chance to stop it, so let's not lose time. |
| `voice_faq_next_steps` | पैसे गए हों तो बताइए क्या हुआ, मैं जाँचकर्ता के लिए शिकायत लिखूँगा। शक वाला संदेश आया हो तो पढ़कर सुनाइए, मैं जाँच दूँगा। | If money was taken, tell me what happened and I will write your complaint for a responder. If you got a suspicious message, read it out and I will check it. |
| `voice_faq_next_steps_report` | आपके हाँ कहने के बाद जाँचकर्ता शिकायत देखकर दर्ज करेगा और बैंक से पैसे रोकने को कहेगा। हर कदम पर आपको SMS आएगा। | Once you confirm, a responder checks your complaint, files it, and asks your bank to hold the money. You will get an SMS at every step. |
| `voice_faq_police` | आप पास के थाने या साइबर सेल भी जा सकते हैं। पर पहले 1930 पर कॉल कीजिए, पैसे रोकने का यही सबसे तेज़ तरीका है। | You can also go to the nearest police station or cyber cell. But call 1930 first, it is the fastest way to stop the money. |
| `voice_faq_shared_otp` | अभी अपने कार्ड पर लिखे बैंक नंबर पर कॉल करके कार्ड और UPI ब्लॉक कराइए, फिर PIN बदलिए। पैसे जा चुके हों तो बताइए, मैं शिकायत लिखूँगा। | Please call your bank right away on the number on your card, block your card and UPI, and then change your PIN. If money has already gone, tell me and I will take your complaint. |
| `voice_faq_utr` | UTR बारह अंकों का लेनदेन नंबर है। यह उस भुगतान के बैंक SMS में, या UPI ऐप में भुगतान की जानकारी में मिलता है। | The UTR is the twelve-digit transaction number. You will find it in your bank's SMS for that payment, or in the payment details in your UPI app. |
| `voice_faq_what_1930` | 1930 सरकार की राष्ट्रीय साइबर क्राइम हेल्पलाइन है। ऑनलाइन धोखे में पैसे गए हों तो इस पर कॉल करें। आप साइबरक्राइम डॉट गॉव डॉट इन पर भी रिपोर्ट कर सकते हैं। | 1930 is the government's national cyber crime helpline. Call it for any money lost to online fraud. You can also report on cybercrime dot gov dot in. |
| `voice_faq_who` | मैं रक्षक गार्डियन का स्वचालित सहायक हूँ, एक कंप्यूटर प्रोग्राम, पुलिस या बैंक नहीं। कुछ भी दर्ज होने से पहले हर शिकायत एक जाँचकर्ता देखता है। | I am an automated assistant of Rakshak Guardian, a computer program, not the police or a bank. A human responder checks every complaint before anything is filed. |
| `voice_fix` | ठीक है। सही जानकारी बताइए। | Okay. Please tell me the correct detail. |
| `voice_fix_v2` | कोई बात नहीं। सही जानकारी क्या है? | No problem. What is the correct detail? |
| `voice_forward_ask` | ज़रूर। संदेश पढ़कर सुनाइए, या सिर्फ़ लिंक बोलिए। या फ़ोन रखकर संदेश 1930X पर फ़ॉरवर्ड कीजिए, हम नतीजा बताने के लिए वापस कॉल करेंगे। | Sure. Read the message out to me, or just say the link. Or hang up and forward it to 1930X, and we will call you back with the result. |
| `voice_greet_back` | नमस्ते जी। बताइए, मैं आपकी क्या मदद करूँ? | Namaste. Please tell me, how can I help you? |
| `voice_hello` | नमस्ते। मैं रक्षक गार्डियन का स्वचालित सहायक हूँ, पुलिस या बैंक नहीं। For English, please speak in English. बताइए, आपके साथ क्या हुआ? | Namaste. This is the automated assistant of Rakshak Guardian, not the police or a bank. Please tell me, what happened? |
| `voice_help` | मैं शक वाला संदेश या लिंक जाँच सकता हूँ, पैसे गए हों तो शिकायत लिख सकता हूँ, और आपके केस की स्थिति बता सकता हूँ। बताइए, क्या करना है? | I can check a suspicious message or link, take your complaint if money was taken, and tell you the status of your case. What would you like to do? |
| `voice_hmm_1` | अच्छा, मैंने सुन लिया। | Okay. |
| `voice_hmm_2` | जी, मैंने नोट कर लिया। | Right. |
| `voice_hmm_3` | जी, मैंने सुन लिया। | I see. |
| `voice_how_help` | अब बताइए, मैं आपकी क्या मदद करूँ? | How can I help you now? |
| `voice_how_help_v2` | बताइए, मैं आपके लिए क्या कर सकता हूँ? | Tell me, what can I do for you? |
| `voice_human_offer` | ज़रूर, आपको जाँचकर्ता से जोड़ता हूँ। | Sure, I will connect you to a responder. |
| `voice_link_again` | लिंक धीरे-धीरे दोबारा बोलिए। | Please say the link again, slowly. |
| `voice_link_none` | लिंक या संदेश समझ नहीं आया। कृपया फ़ोन रखें और संदेश 1930X पर फ़ॉरवर्ड करें, हम वापस कॉल करेंगे। | I could not catch a link or a message. Please hang up and forward the message to 1930X; we will call you back. |
| `voice_link_short` | यह छोटा किया गया लिंक है, असली पता छिपा है। कृपया फ़ोन रखें और पूरा संदेश 1930X पर फ़ॉरवर्ड करें, हम वापस कॉल करेंगे। | This is a shortened link, so its real address is hidden. Please hang up and forward the whole message to 1930X; we will call you back. |
| `voice_menu` | आप कीपैड भी इस्तेमाल कर सकते हैं। पैसे गए हों तो 1 दबाइए। संदेश जाँचना हो तो 2। केस की स्थिति के लिए 3। जाँचकर्ता से बात के लिए 0। | You can also use the keypad. If you lost money, press 1. To check a message, press 2. For your case status, press 3. To talk to a responder, press 0. |
| `voice_no_input` | माफ़ कीजिए, आवाज़ नहीं आई। फिर से बोलिए। | Sorry, I could not hear you. Please say it again. |
| `voice_no_input_v2` | माफ़ कीजिए, लाइन पर आवाज़ नहीं आई। एक बार फिर बोलिए। | Sorry, the line was quiet. Could you say that again? |
| `voice_no_input_v3` | मुझे कुछ सुनाई नहीं दिया। आप बोलिए, मैं सुन रहा हूँ। | I didn't hear anything. Please go ahead and speak. |
| `voice_one_moment` | एक सेकंड रुकिए। | One moment please. |
| `voice_q_amount` | कितने पैसे गए? | How much money was taken? |
| `voice_q_scammer` | पैसा कहाँ गया? UPI ID या फ़ोन नंबर बताइए। नहीं पता तो बस बोल दीजिए। | Where did the money go? Tell me the UPI ID or the phone number. If you don't know, just say so. |
| `voice_q_time` | यह कब हुआ? जैसे, दस मिनट पहले, या ढाई बजे। | When did it happen? For example, ten minutes ago, or at two thirty. |
| `voice_q_utr` | क्या आपके पास बैंक SMS वाला 12 अंकों का UTR नंबर है? उसे कीपैड पर टाइप करके हैश दबाइए, या ना बोलिए। | Do you have the twelve-digit UTR number from your bank SMS? Please type it on the keypad and press hash, or just say no. |
| `voice_reading_check` | धन्यवाद। मैं यह संदेश जाँचता हूँ। | Thank you. Let me check that message. |
| `voice_refusal` | यहाँ सिर्फ़ धोखाधड़ी की रिपोर्ट और संदेश जाँचने में मदद मिलती है। | I can only help with fraud reports and checking messages. |
| `voice_service_busy` | अभी हमारी सेवा व्यस्त है। पैसे गए हों तो अभी 1930 पर कॉल करें। बीप के बाद अपनी बात बताइए, हम वापस कॉल करेंगे। | Our service is busy right now. If money was taken, call 1930 now. Please tell us your problem after the beep, and we will call you back. |
| `voice_sms_copy` | यह नतीजा आपको SMS से भी भेजा है। | We have also sent this result to you by SMS. |
| `voice_stopped` | ठीक है, रोक दिया, अब कुछ सेव नहीं होगा। पैसे गए हों तो 1930 पर कॉल करें। नमस्ते। | Okay, I have stopped and nothing more will be saved. If money was taken, call 1930. Goodbye. |
| `voice_transfer` | आपको जाँचकर्ता से जोड़ रहे हैं। कृपया लाइन पर बने रहें। | Connecting you to a responder. Please stay on the line. |
| `voice_transfer_failed` | अभी कोई जाँचकर्ता उपलब्ध नहीं है। आपकी कॉल सेव है, हम वापस कॉल करेंगे। पैसे गए हों तो अभी 1930 पर कॉल करें। | No responder is free right now. We have saved your call and will call you back. If money was taken, call 1930 now. |
| `voice_transfer_warm` | आपको जाँचकर्ता से जोड़ रहे हैं। आपकी बात मैं उन्हें बता रहा हूँ, आपको दोबारा नहीं बतानी पड़ेगी। कृपया लाइन पर बने रहें। | Connecting you to a responder. I am passing on what you told me, so you will not have to repeat it. Please stay on the line. |
| `voice_verdict_alert` | यह बैंक का सामान्य अलर्ट लगता है। यह भुगतान आपने नहीं किया तो कार्ड पर लिखे बैंक नंबर या 1930 पर अभी कॉल करें। | This looks like a normal bank alert. If you did not make this payment, call the number on your bank card or 1930 now. |
| `voice_verdict_unsure` | इसके बारे में हम पक्का नहीं कह सकते। इसे संदिग्ध मानें: लिंक न खोलें, पैसे न भेजें, बैंक के आधिकारिक नंबर पर पूछें। | We are not sure about this one. Treat it as suspicious: do not click or pay, and check with your bank on its official number. |
