"""Demo data: 3 products, 12 batches, about 1,500 paid orders and one batch with a real problem."""
import random
import time

from sqlalchemy import select

from .ml.radar import severity
from .models import Batch, Complaint, Customer, Order, Product

BAD_BATCH = "VC20-0417"
FIRST = ("Aarav Diya Kabir Ananya Rohan Meera Ishaan Kavya Arjun Priya Vivaan Sneha Aditya Pooja Karan Nisha Dev Riya "
         "Farhan Zoya Harpreet Simran Joseph Maria Tenzin Lakshmi Suresh Fatima Nikhil Tara").split()
LAST = ("Sharma Patel Reddy Nair Singh Khan Das Iyer Gupta Fernandes Joshi Mehta Bose Kaur Rao Thakur Menon Yadav "
        "Chowdhury Pillai").split()
CITY = "Mumbai Delhi Bengaluru Hyderabad Chennai Kolkata Pune Jaipur Lucknow Kochi Mandi Guwahati".split()
PRODUCTS = [("Volt 20W charger", 149900, "Unplug it and cut the cable", "VC20"),
            ("Glide hair dryer", 219900, "Unplug it and cut the cable", "GHD1"),
            ("Pebble power bank", 389900, "Switch it off and tape over the ports", "PPB2")]
BAD = ["It started smoking while my phone was charging", "Got so hot the plastic melted near the plug",
       "Sparks came out when I plugged it in", "Burning smell after ten minutes", "Very hot to touch, stopped using it",
       "The casing cracked from heat", "Small shock when I touched the metal part", "Smoke and a loud pop",
       "Gets hot overnight and leaves a mark on the table", "Stopped working and smells burnt",
       "Sparking at the socket, scared to use it"]
USUAL = ["Box was damaged on arrival", "Colour is different from the photo", "Stopped working after a month",
         "Delivery took too long", "Cable feels loose", "Manual is missing"]


def run(s) -> None:
    if s.scalar(select(Product.id).limit(1)):
        return
    rng, t = random.Random(11), time.time()
    for name, price, step, prefix in PRODUCTS:
        p = Product(name=name, price_paise=price, disable_step=step)
        s.add(p)
        s.flush()
        for lot in ("0415", "0416", "0417", "0418"):
            code = f"{prefix}-{lot}"
            s.add(Batch(code=code, product_id=p.id))
            s.flush()
            n = 200 if code == BAD_BATCH else rng.randint(80, 160)
            people = []
            for _ in range(n):
                f, l = rng.choice(FIRST), rng.choice(LAST)
                people.append(Customer(name=f"{f} {l}", email=f"{f}.{l}{rng.randint(10, 9999)}@example.com".lower(),
                                       phone=f"+91 00000 {rng.randint(0, 99999):05d}", city=rng.choice(CITY), simulated=True,
                                       segment=rng.choices(("web", "app", "store"), (4, 4, 2))[0]))
            s.add_all(people)
            s.flush()
            s.add_all(Order(customer_id=c.id, batch_code=code, amount_paise=price, status="paid",
                            rzp_payment_id=f"pay_mock_{c.id}", created_at=t - rng.uniform(3, 40) * 86400) for c in people)
            texts = BAD if code == BAD_BATCH else rng.sample(USUAL, rng.choice((0, 1, 1, 2)))
            s.add_all(Complaint(batch_code=code, text=x, severity=severity(x), created_at=t - rng.uniform(0, 3) * 86400)
                      for x in texts)
    s.flush()
