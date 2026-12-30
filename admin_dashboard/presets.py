"""Preset notification templates used by the admin console and system events."""

PRESET_TEMPLATES = {
    'welcome': {
        'title': 'Welcome to SpendSmart Bank! 🎉',
        'body': "Your account has been created. We're glad to have you on board. "
                'Once your account is approved, you can start transacting.',
        'icon': 'bi-house-heart',
    },
    'approved': {
        'title': 'Account Approved ✅',
        'body': 'Great news! Your account has been approved and your initial deposit has been credited. '
                'You can now send money, apply for loans, and use all features.',
        'icon': 'bi-check-circle',
    },
    'freeze_warning': {
        'title': 'Account Freeze Notice ⚠️',
        'body': 'Your account has been temporarily frozen due to suspicious activity. '
                'Please contact our support team to resolve this.',
        'icon': 'bi-shield-exclamation',
    },
    'loan_approved': {
        'title': 'Loan Application Approved 💰',
        'body': 'Congratulations! Your loan application has been approved. '
                'The amount will be disbursed to your account shortly.',
        'icon': 'bi-cash-coin',
    },
    'loan_rejected': {
        'title': 'Loan Application Update',
        'body': 'We regret to inform you that your loan application could not be approved at this time. '
                'You may apply again after 90 days or contact support for details.',
        'icon': 'bi-file-x',
    },
    'festival_offer': {
        'title': '🎊 Special Festival Offer!',
        'body': 'Celebrate the festive season with SpendSmart Bank! '
                'Get zero processing fees on personal loans up to ₹5 lakhs this month. '
                'Limited time offer — apply now!',
        'icon': 'bi-gift',
    },
    'rate_update': {
        'title': 'Interest Rate Update 📊',
        'body': 'We have revised our savings account interest rates effective from this month. '
                'Your account now earns a higher rate. Check your account for details.',
        'icon': 'bi-graph-up-arrow',
    },
    'referral': {
        'title': 'Refer & Earn 🤝',
        'body': 'Love SpendSmart Bank? Refer a friend and earn ₹200 cashback when they open an account '
                'and make their first transaction. Share your referral code from your profile page.',
        'icon': 'bi-people',
    },
    'custom': {
        'title': '',
        'body': '',
        'icon': 'bi-bell',
    },
}
