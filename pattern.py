# Millimetres. Origin at far left square center. v increases toward the near row.
anchors=[(0,0),(100,0),(100,70),(0,70)]
checks=[(50,7),(50,63)]
features=[('D'+str(d),x,24,d) for d,x in zip([3,4,6,8,10,12],[10,24,39,55,72,90])]+[('S'+str(d),x,46,d) for d,x in zip([5,10,15,20],[12,32,55,83])]
