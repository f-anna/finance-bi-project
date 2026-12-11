select
    {{ dbt_utils.generate_surrogate_key(['transaction_type']) }} as transaction_type_key,
    transaction_type,
    label,
    type_group
from (values
    ('card_payment',   'Kártyás fizetés',          'Fizetés'),
    ('card_refund',    'Kártyás visszatérítés',    'Fizetés'),
    ('direct_debit',   'Csoportos beszedés',       'Fizetés'),
    ('transfer_out',   'Kimenő átutalás',          'Átutalás'),
    ('transfer_in',    'Bejövő átutalás',          'Átutalás'),
    ('topup',          'Revolut feltöltés',        'Saját mozgás'),
    ('own_transfer',   'Zseb / saját mozgás',      'Saját mozgás'),
    ('exchange',       'Devizaváltás',             'Saját mozgás'),
    ('atm_withdrawal', 'Készpénzfelvétel',         'Készpénz'),
    ('cash_deposit',   'Készpénzbefizetés',        'Készpénz'),
    ('fee',            'Díj',                      'Bank'),
    ('tax',            'Adó',                      'Bank'),
    ('interest',       'Kamat',                    'Bank'),
    ('reward',         'Jutalom',                  'Bank')
) as t(transaction_type, label, type_group)
