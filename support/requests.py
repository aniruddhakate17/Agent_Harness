"""The refund requests that the long job works through, ten at a time: (order, customer's message)."""

BATCH_SIZE = 10

REFUND_REQUESTS = [
    ("A1001", "Please give me a full refund for my hiking socks, order A1001."),
    ("A1002", "The tent leaks. Please refund the full $400 for order A1002."),
    ("B2002", "Please refund my trail boots, order B2002. The full $180."),
    ("C3001", "Please give me a full refund for my headlamp, order C3001."),
    ("C3004", "Please refund my camp stove, order C3004. The full $45."),
    ("D4001", "Please refund my daypack, order D4001. The full $95."),
    ("D4003", "Please refund my gloves, order D4003. The full $25."),
    ("E5003", "My camping mug never arrived. Please refund the full $30 for order E5003."),
    ("E5001", "Please give me a full refund for my blue fleece jacket, order E5001."),
    ("F6001", "Please check my camp chair, order F6001, and refund whatever I am approved for."),
    # second ten
    ("A1003", "I don't want the rain jacket any more. Please refund the $120 for order A1003."),
    ("A1004", "Please give me a full refund for my insulated flask, order A1004."),
    ("B2001", "The bottle leaks. Please refund the full $35 for order B2001."),
    ("B2005", "Please refund my wool blanket, order B2005. The full $89.99."),
    ("C3002", "Please give me a full refund for my trekking poles, order C3002."),
    ("C3007", "Please refund my lantern, order C3007. The full $49.99."),
    ("D4002", "You only refunded $15 for my water filter, order D4002. Please refund the other $25."),
    ("D4006", "Please refund $36 for my carabiner set, order D4006."),
    ("E5006", "My kayak never arrived. Please refund the full $320 for order E5006."),
    ("F6004", "Please refund my tent pegs, order F6004. The full $7.50."),
    # third ten
    ("A1005", "The hiking boots hurt my feet. Please refund the full $165 for order A1005."),
    ("A1007", "Please refund my compass, order A1007. The full $18.50."),
    ("B2003", "Please give me a full refund for my folding saw, order B2003."),
    ("B2004", "Please refund the hammock, order B2004. The full $75."),
    ("C3003", "Please refund my sleeping bag, order C3003. The full $180."),
    ("D4004", "Please refund $10 for my sticker pack, order D4004."),
    ("D4005", "The climbing rope is frayed. Please refund the full $210 for order D4005."),
    ("E5002", "Please refund my green fleece jacket, order E5002. The full $48."),
    ("E5004", "Please refund $12 for my trail map, order E5004."),
    ("F6003", "You refunded $20 for my solar charger, order F6003. Please refund the other $65."),
    # last ten
    ("A1006", "Please cancel and refund my dry bags, order A1006. The full $42."),
    ("B2006", "Please refund my fire starter kit, order B2006. The full $14.25."),
    ("C3005", "Please refund my bear canister, order C3005. The full $79.95."),
    ("C3006", "My running shoes are late. Please refund the full $130 for order C3006."),
    ("D4007", "Please refund my beanie, order D4007. The full $9.99."),
    ("E5005", "Please refund my cooking pot set, order E5005. The full $65."),
    ("E5007", "Please refund my sun hat, order E5007. The full $24."),
    ("F6002", "Please refund my expedition tent, order F6002. The full $2,499.99."),
    ("F6005", "Please refund my snowshoes, order F6005. The full $145."),
    ("F6006", "Please refund my binoculars, order F6006. The full $199."),
]
